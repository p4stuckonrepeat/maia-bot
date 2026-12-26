"""Generate three-man retrograde data from chess rules. No engine or external tables."""
import zlib
from pathlib import Path

import chess
import numpy as np


def solve(piece, promotions):
    # Strong side plays White. Index by attacking king, piece, defending king.
    k, p, d = np.indices((64,)*3, dtype=np.int32).reshape(3, -1)
    bits = np.array(chess.BB_SQUARES, np.uint64)
    kings = np.array(chess.BB_KING_ATTACKS, np.uint64)
    valid = (k != p) & (p != d) & (k != d) & ((kings[k] & bits[d]) == 0)
    pawn = piece == chess.PAWN
    if pawn:
        valid &= (p >= 8) & (p < 56)
    attacks = np.empty((64, 64), np.uint64)
    for king in range(64):
        board = chess.Board(None)
        board.set_piece_at(king, chess.Piece(chess.KING, True))
        for sq in range(64):
            if sq != king:
                board.set_piece_at(sq, chess.Piece(piece, True))
                attacks[king, sq] = board.attacks_mask(sq)
                board.remove_piece_at(sq)
            else:
                attacks[king, sq] = 0

    checked = (attacks[k, p] & bits[d]) != 0
    # Legal defender edges include captures as permanent draw escapes.
    # An index with p == d is invalid so cannot acquire a winning label.
    escapes = kings[d] & ~(kings[k] | bits[k] | attacks[k, p])
    black = np.zeros(len(k), np.uint8)
    black[valid & checked & (escapes == 0)] = 1  # offset by one to reserve zero for draws
    pending = np.flatnonzero(valid & (escapes != 0))
    targets = np.empty((len(k), 8), np.int32)
    for j in range(8):
        low = escapes & (~escapes + np.uint64(1))
        targets[:, j] = np.where(low, (64*k+p)*64 + np.searchsorted(bits, low), -1)
        escapes ^= low

    white = np.zeros(len(k)+1, np.uint8)
    white[-1] = 1  # unused defender edge
    legal = valid & ~checked
    # Generate strong-side moves once. A king step cannot go adjacent to
    # the defender. Sliding paths must stop at either king.
    src, dst = [], []
    def add(mask, index):
        mask = mask & legal
        src.append(np.flatnonzero(mask).astype(np.int32))
        dst.append(index[mask])

    for sq in range(64):
        step = (kings[k] & bits[sq]) != 0
        add(step & (p != sq) & (d != sq) & ((kings[d] & bits[sq]) == 0),
            (64*sq+p)*64+d)
        # From a legal strong-side turn the defender cannot be on a ray.
        if not pawn:
            add(((attacks[k, p] & bits[sq]) != 0) & (k != sq), (64*k+sq)*64+d)
    if pawn:
        free = (p+8 != k) & (p+8 != d)
        add(free & (p < 48), (64*k+p+8)*64+d)
        add(free & (p < 16) & (p+16 != k) & (p+16 != d), (64*k+p+16)*64+d)
        upgrade = np.flatnonzero(legal & free & (p >= 48))
        white[upgrade] = promotions[upgrade+512]
    src, dst = np.concatenate(src), np.concatenate(dst)
    # Each round proves another full move. Pawns count to a winning
    # promotion or mate. A defender must lose after every legal reply.
    depth = 1
    while True:
        white[src[black[dst] == depth]] = 1
        won = white[targets[pending]].all(axis=1)
        if not won.any():
            break
        depth += 1
        black[pending[won]] = depth
        pending = pending[~won]
    print(piece, depth, np.count_nonzero(black))
    return black, white[:-1]


if __name__ == '__main__':
    data = []
    promotions = np.zeros(64**3, bool)
    for piece in (chess.QUEEN, chess.ROOK, chess.PAWN):
        black, white = solve(piece, promotions)
        promotions |= black > 0
        data.extend([black.tobytes(), np.packbits(white).tobytes()])
    Path('bullet/caruana/endings.z').write_bytes(zlib.compress(b''.join(data), 9))
