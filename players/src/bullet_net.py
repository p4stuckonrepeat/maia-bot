"""Legal move descriptors shared by the Bullet trainer and ONNX inference."""
import chess
import numpy as np

VALUE = (0, 1, 3, 3, 5, 9, 12)
ONE = [[int(i == j) for j in range(8)] for i in range(8)]


def cheapest(board, mask):
    if not mask:
        return 0
    for value, pieces in ((1, board.pawns), (3, board.knights | board.bishops),
                          (5, board.rooks), (9, board.queens)):
        if mask & pieces:
            return value
    return 12


def risk(board, side, sq):
    enemy = board.attackers_mask(not side, sq)
    own = board.attackers_mask(side, sq)
    value = VALUE[board.piece_type_at(sq)]
    cost = cheapest(board, enemy)
    return [enemy.bit_count(), own.bit_count(), cost / 5,
            cheapest(board, own) / 5, bool(enemy and not own),
            max(0, value - (cost if own else 0)) / 3 if enemy else 0]


def describe(board, remaining):
    side = board.turn
    flip = 0 if side else 56
    king = board.king(not side)
    zone = chess.BB_KING_ATTACKS[king]
    recent = [m.to_square for m in board.move_stack[-4:][::-1]] + [-1] * 4
    context = [remaining, remaining < .15, min(board.ply(), 100) / 100,
               board.ply() < 16, board.is_check(), side]
    for color in (side, not side):
        context.extend(board.pieces_mask(p, color).bit_count() / 2 for p in range(1, 6))
    moves = list(board.legal_moves)
    rows = []
    before = {m.from_square: None for m in moves}
    for sq in before:
        before[sq] = risk(board, side, sq)
    for m in moves:
        a, b = m.from_square, m.to_square
        piece = board.piece_type_at(a)
        victim = board.piece_type_at(b) or int(board.is_en_passant(m))
        x, y = a ^ flip, b ^ flip
        row = (context + ONE[piece] + ONE[victim] + ONE[m.promotion or 0]
               + ONE[x % 8] + ONE[x // 8] + ONE[y % 8] + ONE[y // 8]
               + [board.is_castling(m), chess.square_distance(a, b) / 7,
                  y // 8 - x // 8, chess.square_distance(b, king) / 7,
                  b == recent[0], a == recent[1], b == recent[2], a == recent[3],
                  len(board.move_stack) >= 2 and b == board.move_stack[-2].from_square,
                  VALUE[victim] / 3, (VALUE[victim] - VALUE[piece]) / 3]
               + before[a])
        board.push(m)
        try:
            attacks = board.attacks_mask(b)
            targets = attacks & board.occupied_co[not side]
            danger = risk(board, side, b)
            row.extend(danger)
            row.extend([board.is_check(), board.is_checkmate(),
                        (attacks & zone).bit_count(), attacks.bit_count() / 8,
                        (attacks & board.occupied_co[side]).bit_count(),
                        (VALUE[victim] / 3 - danger[-1])])
            for group in (board.pawns, board.knights | board.bishops, board.rooks, board.queens):
                row.append((targets & group).bit_count())
            row.append(sum(not board.is_attacked_by(not side, sq) for sq in chess.scan_forward(targets)))
            rows.append(row)
        finally:
            board.pop()
    return moves, np.asarray(rows, dtype=np.float32)


class BulletNet:
    def __init__(self, path):
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        self.net = ort.InferenceSession(str(path), options, providers=['CPUExecutionProvider'])

    def policy(self, board, remaining):
        moves, x = describe(board, remaining)
        if not moves:
            raise ValueError('No legal moves')
        scores = self.net.run(None, {'features': x})[0][:, 0].astype(np.float64)
        p = np.exp(scores - scores.max())
        return moves, p / p.sum()
