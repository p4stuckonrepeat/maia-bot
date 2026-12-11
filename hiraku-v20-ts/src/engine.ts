import { Chess } from 'chess.js';

const VAL: Record<string, number> = { p: 100, n: 320, b: 330, r: 500, q: 900, k: 20000 };

const PST: Record<string, number[]> = {
  p: [0,0,0,0,0,0,0,0, 50,50,50,50,50,50,50,50, 10,10,20,30,30,20,10,10, 5,5,10,25,25,10,5,5, 0,0,0,20,20,0,0,0, 5,-5,-10,0,0,-10,-5,5, 5,10,10,-20,-20,10,10,5, 0,0,0,0,0,0,0,0],
  n: [-50,-40,-30,-30,-30,-30,-40,-50, -40,-20,0,0,0,0,-20,-40, -30,0,10,15,15,10,0,-30, -30,5,15,20,20,15,5,-30, -30,0,15,20,20,15,0,-30, -30,5,10,15,15,10,5,-30, -40,-20,0,5,5,0,-20,-40, -50,-40,-30,-30,-30,-30,-40,-50],
  b: [-20,-10,-10,-10,-10,-10,-10,-20, -10,0,0,0,0,0,0,-10, -10,0,5,10,10,5,0,-10, -10,5,5,10,10,5,5,-10, -10,0,10,10,10,10,0,-10, -10,10,10,10,10,10,10,-10, -10,5,0,0,0,0,5,-10, -20,-10,-10,-10,-10,-10,-10,-20],
  r: [0,0,0,0,0,0,0,0, 5,10,10,10,10,10,10,5, -5,0,0,0,0,0,0,-5, -5,0,0,0,0,0,0,-5, -5,0,0,0,0,0,0,-5, -5,0,0,0,0,0,0,-5, -5,0,0,0,0,0,0,-5, 0,0,0,5,5,0,0,0],
  q: [-20,-10,-10,-5,-5,-10,-10,-20, -10,0,0,0,0,0,0,-10, -10,0,5,5,5,5,0,-10, -5,0,5,5,5,5,0,-5, 0,0,5,5,5,5,0,-5, -10,5,5,5,5,5,0,-10, -10,0,5,0,0,0,0,-10, -20,-10,-10,-5,-5,-10,-10,-20],
  k: [-30,-40,-40,-50,-50,-40,-40,-30, -30,-40,-40,-50,-50,-40,-40,-30, -30,-40,-40,-50,-50,-40,-40,-30, -30,-40,-40,-50,-50,-40,-40,-30, -20,-30,-30,-40,-40,-30,-30,-20, -10,-20,-20,-20,-20,-20,-20,-10, 20,20,0,0,0,20,20,20, 20,30,10,0,0,10,30,20]
};

const MATE = 30000;
const INF = 100000;

type Move = { from: string; to: string; san: string; captured?: string; promotion?: string };

type TTBound = 'exact' | 'lower' | 'upper';
type TTEntry = { value: number; bound: TTBound };

export class Engine {
  private tt = new Map<string, TTEntry>();
  private killers: string[][] = Array.from({ length: 24 }, () => []);
  private history = new Map<string, number>();
  public nodes = 0;
  private stopped = false;
  private started = 0;

  constructor(public maxDepth = 4, public maxMs = 2000, public maxNodes = 300000) {}

  evaluate(chess: Chess): number {
    const board = chess.board();
    let score = 0;
    for (let r = 0; r < 8; r++) {
      for (let f = 0; f < 8; f++) {
        const sq = board[r][f];
        if (!sq) continue;
        const idx = (sq.color === 'w' ? r : 7 - r) * 8 + f;
        const v = VAL[sq.type] + PST[sq.type][idx];
        score += sq.color === 'w' ? v : -v;
      }
    }
    return chess.turn() === 'w' ? score : -score;
  }

  private tick(): boolean {
    if (this.stopped) return true;
    if ((this.nodes & 0x7ff) === 0) {
      if (Date.now() - this.started > this.maxMs || this.nodes > this.maxNodes) {
        this.stopped = true;
        return true;
      }
    }
    return false;
  }

  search(chess: Chess, depth: number, alpha: number, beta: number, ply: number): number {
    this.nodes++;
    if (this.tick()) return 0;
    if (depth === 0) return this.evaluate(chess);

    const key = chess.fen() + '|' + depth;
    const hit = this.tt.get(key);
    if (hit) {
      if (hit.bound === 'exact') return hit.value;
      if (hit.bound === 'lower' && hit.value >= beta) return hit.value;
      if (hit.bound === 'upper' && hit.value <= alpha) return hit.value;
    }

    const moves = chess.moves({ verbose: true }) as Move[];
    if (moves.length === 0) return chess.inCheck() ? -MATE + ply : 0;
    this.order(moves, ply);

    const alphaOrig = alpha;
    let best = -INF;
    for (const m of moves) {
      chess.move(m);
      const s = -this.search(chess, depth - 1, -beta, -alpha, ply + 1);
      chess.undo();
      if (this.stopped) return 0;
      if (s > best) best = s;
      if (s > alpha) alpha = s;
      if (alpha >= beta) {
        if (!m.captured) {
          const k = this.killers[ply];
          const kk = m.from + m.to;
          if (k.length < 2) k.unshift(kk);
          else { k[1] = k[0]; k[0] = kk; }
          this.history.set(kk, (this.history.get(kk) || 0) + depth * depth);
        }
        break;
      }
    }

    const bound: TTBound = best >= beta ? 'lower' : best <= alphaOrig ? 'upper' : 'exact';
    this.tt.set(key, { value: best, bound });
    return best;
  }

  private order(moves: Move[], ply: number): void {
    const ks = new Set(this.killers[ply] || []);
    moves.sort((a, b) => this.orderScore(b, ks) - this.orderScore(a, ks));
  }

  private orderScore(m: Move, killers: Set<string>): number {
    let s = 0;
    if (m.captured) s += 5000;
    if (m.promotion) s += 3000;
    const k = m.from + m.to;
    if (killers.has(k)) s += 4000;
    s += this.history.get(k) || 0;
    return s;
  }

  bestMove(chess: Chess, dropProb = 0.07, dropMargin = 400): { uci: string; san: string; eval_cp: number } | null {
    this.nodes = 0;
    this.stopped = false;
    this.started = Date.now();
    const root = chess.moves({ verbose: true }) as Move[];
    if (root.length === 0) return null;

    let ranked: Array<{ move: Move; score: number }> = [];

    for (let d = 1; d <= this.maxDepth; d++) {
      const scores: Array<{ move: Move; score: number }> = [];
      for (const m of root) {
        chess.move(m);
        const s = -this.search(chess, d - 1, -INF, INF, 1);
        chess.undo();
        if (this.stopped) break;
        scores.push({ move: m, score: s });
      }
      if (this.stopped) break;
      scores.sort((a, b) => b.score - a.score);
      ranked = scores;
    }

    if (!ranked.length) {
      for (const m of root) {
        chess.move(m);
        const s = -this.evaluate(chess);
        chess.undo();
        ranked.push({ move: m, score: s });
      }
      ranked.sort((a, b) => b.score - a.score);
    }

    let top = ranked[0];
    if (ranked.length >= 3 && top.score - ranked[1].score > dropMargin && Math.random() < dropProb) {
      top = ranked[1];
    }
    return { uci: top.move.from + top.move.to + (top.move.promotion || ''), san: top.move.san, eval_cp: top.score };
  }
}

export function boardArrayToFen(board: any[], side: string, castle: string): string {
  let fen = '';
  for (let rank = 8; rank >= 1; rank--) {
    let empty = 0;
    for (let file = 0; file < 8; file++) {
      const idx = (8 - rank) * 8 + file;
      const p = board[idx];
      if (!p) { empty++; continue; }
      if (empty) { fen += empty; empty = 0; }
      fen += p.c === 'w' ? p.p.toUpperCase() : p.p.toLowerCase();
    }
    if (empty) fen += empty;
    if (rank > 1) fen += '/';
  }
  return `${fen} ${side || 'w'} ${castle || '-'} - 0 1`;
}
