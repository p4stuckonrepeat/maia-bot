# language: Python 3.11, python-chess >= 1.10
import time, random
import chess

VAL = {'p': 100, 'n': 320, 'b': 330, 'r': 500, 'q': 900, 'k': 20000}

PST = {
    'p': [0,0,0,0,0,0,0,0, 50,50,50,50,50,50,50,50, 10,10,20,30,30,20,10,10, 5,5,10,25,25,10,5,5, 0,0,0,20,20,0,0,0, 5,-5,-10,0,0,-10,-5,5, 5,10,10,-20,-20,10,10,5, 0,0,0,0,0,0,0,0],
    'n': [-50,-40,-30,-30,-30,-30,-40,-50, -40,-20,0,0,0,0,-20,-40, -30,0,10,15,15,10,0,-30, -30,5,15,20,20,15,5,-30, -30,0,15,20,20,15,0,-30, -30,5,10,15,15,10,5,-30, -40,-20,0,5,5,0,-20,-40, -50,-40,-30,-30,-30,-30,-40,-50],
    'b': [-20,-10,-10,-10,-10,-10,-10,-20, -10,0,0,0,0,0,0,-10, -10,0,5,10,10,5,0,-10, -10,5,5,10,10,5,5,-10, -10,0,10,10,10,10,0,-10, -10,10,10,10,10,10,10,-10, -10,5,0,0,0,0,5,-10, -20,-10,-10,-10,-10,-10,-10,-20],
    'r': [0,0,0,0,0,0,0,0, 5,10,10,10,10,10,10,5, -5,0,0,0,0,0,0,-5, -5,0,0,0,0,0,0,-5, -5,0,0,0,0,0,0,-5, -5,0,0,0,0,0,0,-5, -5,0,0,0,0,0,0,-5, 0,0,0,5,5,0,0,0],
    'q': [-20,-10,-10,-5,-5,-10,-10,-20, -10,0,0,0,0,0,0,-10, -10,0,5,5,5,5,0,-10, -5,0,5,5,5,5,0,-5, 0,0,5,5,5,5,0,-5, -10,5,5,5,5,5,0,-10, -10,0,5,0,0,0,0,-10, -20,-10,-10,-5,-5,-10,-10,-20],
    'k': [-30,-40,-40,-50,-50,-40,-40,-30, -30,-40,-40,-50,-50,-40,-40,-30, -30,-40,-40,-50,-50,-40,-40,-30, -30,-40,-40,-50,-50,-40,-40,-30, -20,-30,-30,-40,-40,-30,-30,-20, -10,-20,-20,-20,-20,-20,-20,-10, 20,20,0,0,0,20,20,20, 20,30,10,0,0,10,30,20]
}

_PST_WHITE = [ (7 - s//8)*8 + (s%8) for s in range(64) ]
_PST_BLACK = [ _PST_WHITE[chess.square_mirror(s)] for s in range(64) ]

MATE = 30000
INF  = 100000

class Engine:
    def __init__(self, max_depth=7, max_seconds=2.0, max_nodes=500_000):
        self.max_depth   = max_depth
        self.max_seconds = max_seconds
        self.max_nodes   = max_nodes
        self.tt          = {}
        self.killers     = [[] for _ in range(24)]
        self.history     = {}
        self.nodes       = 0
        self.stopped     = False
        self.start       = 0.0

    def evaluate(self, board):
        score = 0
        for sq in chess.SQUARES:
            p = board.piece_at(sq)
            if p is None: continue
            sym = p.symbol().lower()
            idx = _PST_WHITE[sq] if p.color == chess.WHITE else _PST_BLACK[sq]
            v = VAL[sym] + PST[sym][idx]
            score += v if p.color == chess.WHITE else -v
        return score if board.turn == chess.WHITE else -score

    def _tick(self):
        if self.stopped: return True
        if (self.nodes & 0x7FF) == 0:
            if time.monotonic() - self.start > self.max_seconds or self.nodes > self.max_nodes:
                self.stopped = True
                return True
        return False

    def search(self, board, depth, alpha, beta, ply):
        self.nodes += 1
        if self._tick(): return 0
        if depth == 0: return self.evaluate(board)
        key = (board.fen(), depth)
        hit = self.tt.get(key)
        if hit is not None: return hit
        moves = list(board.legal_moves)
        if not moves: return -MATE + ply if board.is_check() else 0
        self._order(board, moves, ply)
        best = -INF
        for m in moves:
            board.push(m)
            s = -self.search(board, depth-1, -beta, -alpha, ply+1)
            board.pop()
            if self.stopped: return 0
            if s > best: best = s
            if s > alpha: alpha = s
            if alpha >= beta:
                if not board.is_capture(m):
                    k = self.killers[ply]
                    if len(k) < 2: k.insert(0, m)
                    else: k[1] = k[0]; k[0] = m
                    self.history[m] = self.history.get(m, 0) + depth*depth
                break
        self.tt[key] = best
        return best

    def _order(self, board, moves, ply):
        ks = set(self.killers[ply]) if ply < len(self.killers) else set()
        def k(m):
            s = 0
            if board.is_capture(m): s += 5000
            if m.promotion: s += 3000
            if m in ks: s += 4000
            s += self.history.get(m, 0)
            return -s
        moves.sort(key=k)

    def best_move(self, board, drop_prob=0.07, drop_margin=400):
        self.nodes   = 0
        self.stopped = False
        self.start   = time.monotonic()
        root = list(board.legal_moves)
        if not root: return None
        ranked = []
        alpha = -INF
        for d in range(1, self.max_depth+1):
            scores = []
            for m in root:
                board.push(m)
                s = -self.search(board, d-1, -INF, -alpha, 1)
                board.pop()
                if self.stopped: break
                scores.append((m, s))
                if s > alpha: alpha = s
            if self.stopped: break
            scores.sort(key=lambda x: -x[1])
            ranked = scores
            if ranked: alpha = ranked[0][1] - 50
        if not ranked:
            for m in root:
                board.push(m); s = -self.evaluate(board); board.pop()
                ranked.append((m, s))
            ranked.sort(key=lambda x: -x[1])
        top = ranked[0]
        if len(ranked) >= 3 and (top[1] - ranked[1][1]) > drop_margin and random.random() < drop_prob:
            top = ranked[1]
        return top
