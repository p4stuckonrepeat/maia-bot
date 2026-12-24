"""Board -> network input, and move <-> policy index (numpy + python-chess only)."""
import chess, numpy as np
NPOL = 64*64 + 8*24          # from-to plus q/r/b promotions (plain from-to = knight promotion)
CAP50 = 99                   # Leela nets were never trained past the 50-move limit and blow up there
PIECES = [chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN, chess.KING]

def move_index(m, black):
    f, t = m.from_square, m.to_square
    if black: f ^= 56; t ^= 56
    if m.promotion and m.promotion != chess.KNIGHT:
        k = {chess.QUEEN: 0, chess.ROOK: 1, chess.BISHOP: 2}[m.promotion]
        return 4096 + (f-48)*24 + (t-56)*3 + k
    return f*64 + t

def net_move(board, m):
    """Leela writes castling as king-takes-rook."""
    if board.is_castling(m):
        rank = m.from_square & 56
        return chess.Move(m.from_square, rank + (7 if chess.square_file(m.to_square) > 4 else 0))
    return m

def legal_indices(board, king_takes_rook):
    ms = list(board.legal_moves); b = board.turn == chess.BLACK
    return ms, np.array([move_index(net_move(board, m) if king_takes_rook else m, b) for m in ms], np.int32)

def snapshot(b):
    """12 absolute-orientation bitboards (white PNBRQK, black PNBRQK) + repeated? flag."""
    w, bl = b.occupied_co[True], b.occupied_co[False]
    bbs = [b.pawns, b.knights, b.bishops, b.rooks, b.queens, b.kings]
    return [x & w for x in bbs] + [x & bl for x in bbs]

def swap(x): return int.from_bytes(x.to_bytes(8, 'little'), 'big')

class History:
    """Incrementally tracks a game; record() gives the compact network input."""
    def __init__(s, board=None):
        s.board = board.copy(stack=False) if board else chess.Board()
        s.pad = board is not None and board.fen() != chess.STARTING_FEN
        s.snaps, s.seen = [], {}
        s._add()
    def _add(s):
        k = s.board._transposition_key(); r = s.seen.get(k, 0); s.seen[k] = r+1
        s.snaps.append((snapshot(s.board), r > 0))
    def push(s, m):
        s.board.push(m); s._add()
    def record(s):
        b = s.board; black = b.turn == chess.BLACK
        bb = np.zeros((8, 12), np.uint64); rep = 0
        last = s.snaps[-8:][::-1]
        if s.pad and len(last) < 8: last = last + [last[-1]]*(8-len(last))
        for i, (p, r) in enumerate(last):
            if black: p = [swap(x) for x in p[6:]+p[:6]]
            bb[i] = p
            if r: rep |= 1 << i
        us = b.turn
        c = (b.has_queenside_castling_rights(us) | b.has_kingside_castling_rights(us) << 1 |
             b.has_queenside_castling_rights(not us) << 2 | b.has_kingside_castling_rights(not us) << 3)
        return bb, np.array([rep, c, black, min(b.halfmove_clock, 255)], np.uint8)

def planes(bb, meta):
    """(N,8,12) uint64, (N,4) uint8 -> (N,112,8,8) float32"""
    n = len(bb); out = np.zeros((n, 112, 8, 8), np.float32)
    bits = np.unpackbits(np.ascontiguousarray(bb).view(np.uint8).reshape(n, 8, 12, 8), axis=-1, bitorder='little')
    for i in range(8):
        out[:, i*13:i*13+12] = bits[:, i].reshape(n, 12, 8, 8)
        out[:, i*13+12] = ((meta[:, 0] >> i) & 1)[:, None, None]
    for j in range(4): out[:, 104+j] = ((meta[:, 1] >> j) & 1)[:, None, None]
    out[:, 108] = meta[:, 2][:, None, None]; out[:, 109] = np.minimum(meta[:, 3], CAP50)[:, None, None]; out[:, 111] = 1
    return out
