import type { VercelRequest, VercelResponse } from '@vercel/node';
import { Chess } from 'chess.js';
import { Engine, boardArrayToFen } from '../src/engine.js';

export default function handler(req: VercelRequest, res: VercelResponse) {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'POST, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'content-type');
  if (req.method === 'OPTIONS') return res.status(200).end();
  if (req.method !== 'POST') return res.status(405).json({ error: 'method not allowed' });

  const body = req.body || {};
  const { fen, board, side, castle, depth = 6, max_seconds = 2.0 } = body;

  let chess: Chess;
  try {
    if (fen) chess = new Chess(fen);
    else if (board) chess = new Chess(boardArrayToFen(board, side, castle));
    else return res.status(400).json({ error: 'no fen or board' });
  } catch (e) {
    return res.status(400).json({ error: 'bad board: ' + (e as Error).message });
  }
  if (chess.isGameOver()) return res.status(400).json({ error: 'game over' });

  const t0 = Date.now();
  const eng = new Engine(depth, Math.round(max_seconds * 1000));
  const result = eng.bestMove(chess);
  if (!result) return res.status(500).json({ error: 'no move' });

  return res.status(200).json({
    uci: result.uci,
    san: result.san,
    eval_cp: result.eval_cp,
    depth,
    root_scores: [
      { uci: result.uci, eval_cp: result.eval_cp, depth },
    ],
    nodes: eng.nodes,
    ms: Date.now() - t0,
  });
}
