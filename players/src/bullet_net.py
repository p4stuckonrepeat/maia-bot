"""Legal move descriptors shared by the Bullet trainer and ONNX inference."""
import json
from pathlib import Path

import chess
import numpy as np

if __package__:
    from . import bullet_endings
else:
    import bullet_endings

TACTICAL_FEATURES = 207
FEATURES = TACTICAL_FEATURES + 80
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


def structure(board):
    features = []
    for side in (board.turn, not board.turn):
        pawns = board.pieces_mask(chess.PAWN, side)
        if not side:
            pawns = chess.flip_vertical(pawns)
        for file in chess.BB_FILES:
            mask = pawns & file
            # Progress of the leading pawn and a separate missing-pawn flag.
            features.extend([(mask.bit_length() - 1) // 8 / 3 if mask else 0, not mask])
    return features


def exposure(board, side):
    """Approximate the most valuable loose piece and how many pieces need help."""
    worst = count = 0
    pieces = board.occupied_co[side] & ~(board.pawns | board.kings)
    for sq in chess.scan_forward(pieces):
        enemies = board.attackers_mask(not side, sq)
        if not enemies:
            continue
        cost = cheapest(board, enemies) if board.is_attacked_by(side, sq) else 0
        loss = VALUE[board.piece_type_at(sq)] - cost
        if loss > 0:
            count += 1
            worst = max(worst, loss)
    return worst, count


def pawn_shape(board, side):
    own = board.pieces_mask(chess.PAWN, side)
    enemy = board.pieces_mask(chess.PAWN, not side)
    doubled = isolated = passed = 0
    for sq in chess.scan_forward(own):
        file = chess.BB_FILES[sq % 8]
        adjacent = chess.shift_left(file) | chess.shift_right(file)
        doubled += (own & file).bit_count() > 1
        isolated += not (own & adjacent)
        ahead = chess.BB_ALL << (8 * (sq // 8 + 1)) if side else (1 << (8 * (sq // 8))) - 1
        if not (enemy & (file | adjacent) & ahead):
            passed += (sq // 8 if side else 7 - sq // 8) / 6
    return doubled, isolated, passed


def move_context(board, moves, attack_pairs):
    """Relationships between each candidate and the last three turns per side."""
    side = board.turn
    own, enemy = board.occupied_co[side], board.occupied_co[not side]
    own_king, king = board.king(side), board.king(not side)
    zone = chess.BB_KING_ATTACKS[king]
    guard = chess.BB_KING_ATTACKS[own_king]
    recent = board.move_stack[-6:][::-1]
    pressure = 0
    support = 0
    for i, move in enumerate(recent):
        sq = move.to_square
        if i % 2:
            if own & (1 << sq):
                support |= board.attacks_mask(sq)
        elif enemy & (1 << sq):
            pressure |= board.attacks_mask(sq)
    last = recent[0].to_square if recent else None
    prev = recent[1].to_square if len(recent) > 1 else None
    last_attack = board.attacks_mask(last) if last is not None else 0
    prev_attack = board.attacks_mask(prev) if prev is not None else 0
    captured = False
    if recent:
        before = board.copy(stack=1)
        before.pop()
        captured = before.is_capture(recent[0])
    # A defender can relieve pressure on a threatened piece without moving it.
    exposed = last_attack & own & ~board.pawns
    heavy = board.queens | board.rooks
    minors = board.knights | board.bishops
    pawns = board.pawns
    rows = []
    for move, (old, attacks) in zip(moves, attack_pairs, strict=True):
        a, b = move.from_square, move.to_square
        source, dest = 1 << a, 1 << b
        new = attacks & ~old
        other = own ^ source
        file = chess.BB_FILES[b % 8]
        row = [
            captured, captured and b == last, a == prev and bool(source & last_attack),
            bool(source & last_attack), bool(dest & last_attack),
            bool(source & pressure), bool(dest & pressure),
            bool(source & support), bool(dest & support), bool(dest & prev_attack),
            last is not None and bool(attacks & (1 << last)),
            prev is not None and bool(attacks & (1 << prev) & other),
            bool(new & prev_attack & enemy), bool(new & exposed & other),
            bool(old & exposed), bool(last_attack & zone), bool(last_attack & guard),
            (new & zone).bit_count(), (new & guard).bit_count(),
            (old & ~attacks & guard).bit_count(), (old & ~attacks & zone).bit_count(),
            bool(new & heavy & enemy), bool(new & minors & enemy),
            bool(new & heavy & other), bool(new & minors & other),
            bool(old & ~attacks & enemy & ~pawns),
            bool(attacks & pawns & other), bool(new & pawns & enemy),
            bool(file & pawns & enemy), bool(file & heavy & other),
            chess.square_distance(a, own_king) / 7, chess.square_distance(b, own_king) / 7,
            abs(a % 8 - b % 8) / 7, abs(a // 8 - b // 8) / 7,
            a % 8 == b % 8, a // 8 == b // 8,
            (attacks & ~other).bit_count() / 8, (old & ~own).bit_count() / 8,
            bool(dest & guard), bool(dest & zone),
        ]
        for half in (recent[::2], recent[1::2]):
            row.extend([any(m.from_square == a for m in half),
                        any(m.from_square == b for m in half),
                        any(m.to_square == a for m in half),
                        any(m.to_square == b for m in half)])
        rows.append(row)
    return np.asarray(rows, dtype=np.float32)


def turn_context(board, moves, attack_pairs):
    """What changed since we planned our previous move, from our perspective?"""
    side = board.turn
    own, enemy = board.occupied_co[side], board.occupied_co[not side]
    king = board.king(not side)
    before = board.copy(stack=2)
    recent = []
    for _ in range(2):
        if not before.move_stack:
            recent.append([0] * 16)
            continue
        check = before.is_check()
        move = before.pop()
        piece = before.piece_type_at(move.from_square)
        victim = before.piece_type_at(move.to_square) or int(before.is_en_passant(move))
        recent.append(ONE[piece][1:7] + ONE[victim][:6] + [
            check, before.is_check(), before.is_castling(move), bool(move.promotion)])
    context = recent[0] + recent[1]

    # Compare both sides' control before our last turn and now. A discovered
    # attack can come from a different piece than the one the opponent moved.
    def control(position, color):
        result = 0
        for sq in chess.scan_forward(position.occupied_co[color]):
            result |= position.attacks_mask(sq)
        return result

    danger, support = control(board, not side), control(board, side)
    old_danger, old_support = control(before, not side), control(before, side)
    threats = danger & ~old_danger
    opened = support & ~old_support
    lost = old_support & ~support
    freed = old_danger & ~danger
    zone = chess.BB_KING_ATTACKS[king]
    theirs = board.pawns & enemy
    ours = board.pawns & own
    pawn_danger = 0
    for sq in chess.scan_forward(theirs):
        pawn_danger |= board.attacks_mask(sq)
    last = board.move_stack[-1] if board.move_stack else None
    prev = board.move_stack[-2] if len(board.move_stack) >= 2 else None
    rows = []
    for move, (attacks, after) in zip(moves, attack_pairs, strict=True):
        a, b = move.from_square, move.to_square
        source, dest = 1 << a, 1 << b
        file = chess.BB_FILES[b % 8]
        rank = chess.BB_RANKS[b // 8]
        ahead = chess.BB_ALL << (8 * (b // 8 + 1)) if side else (1 << (8 * (b // 8))) - 1
        passed = not (theirs & ahead & (file | chess.shift_left(file) | chess.shift_right(file)))
        # Rays from the proposed square after the source has been vacated.
        occupied = board.occupied ^ source
        straight = chess.BB_FILE_ATTACKS[b][occupied & chess.BB_FILE_MASKS[b]]
        straight |= chess.BB_RANK_ATTACKS[b][occupied & chess.BB_RANK_MASKS[b]]
        diagonal = chess.BB_DIAG_ATTACKS[b][occupied & chess.BB_DIAG_MASKS[b]]
        others = own ^ source
        fresh = after & ~attacks
        captures = after & enemy
        protected = after & others
        rows.append(context + [
            # Which pieces or squares were newly exposed, freed or defended?
            bool(source & threats), bool(dest & threats), bool(source & freed), bool(dest & freed),
            bool(source & opened), bool(dest & opened), bool(source & lost), bool(dest & lost),
            bool(fresh & threats & others), bool(fresh & lost & others),
            bool(fresh & opened & enemy), bool(dest & opened & enemy),
            bool(dest & before.occupied), bool(source & before.occupied_co[side]),
            bool(attacks & threats & others), bool(fresh & zone & support),
            # Coordination, pawn shelter and pressure by type of target.
            bool(source & pawn_danger), bool(dest & pawn_danger),
            bool(captures & ~pawn_danger & ~board.pawns), bool(captures & ~danger),
            bool(captures & board.queens), bool(captures & board.rooks),
            bool(captures & board.knights), bool(captures & board.bishops),
            bool(protected & board.queens), bool(protected & board.rooks),
            bool(protected & board.knights), bool(protected & board.bishops),
            bool(protected & danger & ~board.pawns), bool(captures & support & ~board.pawns),
            bool(board.attackers_mask(side, b) & others & board.pawns),
            bool(dest & (chess.BB_D4 | chess.BB_E4 | chess.BB_D5 | chess.BB_E5)),
            bool(file & ours & others), bool(rank & others & board.rooks),
            bool(passed and source & ours), bool(file & ahead & theirs),
            bool(diagonal & board.kings & enemy), bool(straight & board.kings & enemy),
            # Opening a line, following a file, or improving mobility.
            bool(last and chess.between(a, b) & (1 << last.from_square)),
            bool(prev and chess.between(a, b) & (1 << prev.from_square)),
            bool(prev and a == prev.to_square and b % 8 == prev.from_square % 8),
            bool(last and b % 8 == last.to_square % 8),
            (attacks & ~own & ~danger).bit_count() / 8,
            (after & ~others & ~danger).bit_count() / 8,
            (after & ~others & ~pawn_danger).bit_count() / 8,
            (fresh & ~others & ~danger).bit_count() / 8,
            (straight & ~others).bit_count() / 8, (diagonal & ~others).bit_count() / 8,
        ])
    return np.asarray(rows, dtype=np.float32)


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
    loose, count = exposure(board, side)
    threat, _ = exposure(board, not side)
    structure_before = structure(board)
    shape = pawn_shape(board, side)
    context.extend([loose / 3, count, threat / 3, board.has_castling_rights(side)])
    moves = list(board.legal_moves)
    if not moves:
        return moves, np.empty((0, FEATURES), dtype=np.float32)
    rows, attack_pairs = [], []
    before = {m.from_square: None for m in moves}
    for sq in before:
        before[sq] = risk(board, side, sq)
    for m in moves:
        a, b = m.from_square, m.to_square
        piece = board.piece_type_at(a)
        victim = board.piece_type_at(b) or int(board.is_en_passant(m))
        x, y = a ^ flip, b ^ flip
        castle = board.is_castling(m)
        row = (context + ONE[piece] + ONE[victim] + ONE[m.promotion or 0]
               + ONE[x % 8] + ONE[x // 8] + ONE[y % 8] + ONE[y // 8]
               + [castle, chess.square_distance(a, b) / 7,
                  y // 8 - x // 8, chess.square_distance(b, king) / 7,
                  b == recent[0], a == recent[1], b == recent[2], a == recent[3],
                  len(board.move_stack) >= 2 and b == board.move_stack[-2].from_square,
                  VALUE[victim] / 3, (VALUE[victim] - VALUE[piece]) / 3]
               + before[a])
        previous = board.attacks_mask(a)
        retreat = (len(board.move_stack) >= 2 and a == recent[1]
                   and b == board.move_stack[-2].from_square)
        board.push(m)
        try:
            attacks = board.attacks_mask(b)
            attack_pairs.append((previous, attacks))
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
            left, n = exposure(board, side)
            created, forks = exposure(board, not side)
            new_shape = pawn_shape(board, side) if piece == chess.PAWN or victim == chess.PAWN else shape
            row.extend([(loose - left) / 3, left / 3, n, (VALUE[victim] - left) / 3,
                        created / 3, (created - threat) / 3, forks, retreat,
                        (attacks & ~previous & zone).bit_count(),
                        (attacks & ~previous & board.occupied_co[side] & ~board.pawns).bit_count(),
                        piece == chess.KING and not castle,
                        piece in (chess.KNIGHT, chess.BISHOP) and x // 8 == 0,
                        bool(board.pawns & board.occupied_co[side] & chess.BB_FILES[b % 8]),
                        (board.pawns & chess.BB_KING_ATTACKS[board.king(side)]
                         & board.occupied_co[side]).bit_count()])
            row.extend(new - old for new, old in zip(new_shape, shape))
            row.extend(structure_before)
            rows.append(row)
        finally:
            board.pop()
    relations = move_context(board, moves, attack_pairs)
    changes = turn_context(board, moves, attack_pairs)
    return moves, np.concatenate((np.asarray(rows, dtype=np.float32), relations, changes), axis=1)


def edge_distance(sq):
    rank, file = divmod(sq, 8)
    return min(rank, file, 7 - rank, 7 - file)


def mate_next(board, escapes):
    """Can we deliver mate after every king escape?"""
    for escape in escapes:
        board.push(escape)
        try:
            for move in board.legal_moves:
                if not board.gives_check(move):
                    continue
                board.push(move)
                try:
                    if board.is_checkmate():
                        break
                finally:
                    board.pop()
            else:
                return False
        finally:
            board.pop()
    return True


def confinement(board, escapes):
    """Estimate the worst escape using the heavy piece barrier and king support."""
    heavy = chess.msb(board.rooks | board.queens)
    rank, file = divmod(heavy, 8)
    king = board.king(not board.turn)
    worst = 0
    for escape in escapes:
        target = escape.to_square
        y, x = divmod(target, 8)
        width = file if x < file else 7 - file
        height = rank if y < rank else 7 - rank
        # A check may send the king to either side. If our own king blocks
        # a line of the rook, do not count that line as a barrier.
        area = (width if x != file else 8) * (height if y != rank else 8)
        distance = chess.square_distance(king, target)
        approach = chess.square_manhattan_distance(king, target)
        worst = max(worst, .48 * area + 2.5 * distance + approach + 2.6 * edge_distance(target))
    return worst


def finish_ending(board, moves, probabilities):
    """Handle immediate endings and help a heavy piece corner a lone king."""
    side = board.turn
    own, enemy = board.occupied_co[side], board.occupied_co[not side]
    if (len(moves) < 2 or not own & (board.rooks | board.queens)
            or enemy & ~(board.kings | board.pawns) or enemy.bit_count() > 2):
        return probabilities
    safe = probabilities.copy()
    mates = np.zeros_like(safe)
    setups = np.zeros_like(safe)
    projected = np.zeros(len(moves), dtype=int)
    repeated = np.zeros(len(moves), dtype=bool)
    bare = enemy.bit_count() == 1
    king = board.king(not side)
    distance = chess.square_distance(board.king(side), king)
    for i, move in enumerate(moves):
        board.push(move)
        try:
            if board.is_checkmate():
                mates[i] = probabilities[i]
            elif board.is_stalemate():
                safe[i] = 0.
            elif bare:
                # Against a lone king, support the mating piece and confine the king.
                repeated[i] = board.is_repetition(2)
                pieces = board.occupied_co[side] & ~board.pawns
                if any(board.generate_legal_captures(to_mask=pieces)):
                    safe[i] = 0.
                else:
                    approach = distance - chess.square_distance(board.king(side), king)
                    escapes = list(board.legal_moves)
                    heavy = (board.rooks | board.queens).bit_count()
                    if len(escapes) <= 3 and mate_next(board, escapes):
                        setups[i] = max(safe[i], .001)
                        continue
                    if heavy == 1 and not (board.bishops | board.knights):
                        if board.pawns:
                            # Estimate king and heavy-piece coordination without the
                            # spare pawns. All legality and mate tests use the real board.
                            reduced = board.copy(stack=False)
                            for sq in chess.scan_forward(reduced.pawns):
                                reduced.remove_piece_at(sq)
                            projected[i] = bullet_endings.distance(reduced, side)
                        cost = confinement(board, escapes) + 1.1 * len(escapes)
                        safe[i] = safe[i] ** .2 * 2. ** (-1.25 * cost)
                        continue
                    if heavy >= 2:
                        # Ladder checks are useful when they drive the king out.
                        worst = max(edge_distance(m.to_square) for m in escapes)
                        cost = 4 * worst + len(escapes) - 2 * int(board.is_check())
                        safe[i] = safe[i] ** .25 * 2. ** (-cost)
                        continue
                    # Cut off the most central escape before bringing the king up.
                    center = max((edge_distance(m.to_square)
                                  for m in escapes), default=0)
                    # Progress with a safe passer instead of shuffling behind it.
                    advance = 0
                    if move.promotion == chess.QUEEN:
                        advance = 6
                    elif board.piece_type_at(move.to_square) == chess.PAWN:
                        if not any(m.to_square == move.to_square for m in escapes):
                            advance = 3
                    safe[i] = safe[i] ** .28 * 2. ** (3 * approach + advance - len(escapes) - center)
        finally:
            board.pop()
    if mates.sum():
        return mates / mates.sum()
    if setups.any():
        return setups / setups.sum()
    # Against a bare king, avoid returning to an earlier position whenever
    # another safe move exists, even with other pieces still on the board.
    if repeated.any() and safe[~repeated].any():
        safe[repeated] = 0.
    usable = (safe > 0) & (projected > 0)
    if usable.any():
        safe[~usable | (projected > projected[usable].min())] = 0.
    total = safe.sum()
    return safe / total if total else probabilities


def material_gain(board, move):
    victim = board.piece_type_at(move.to_square) or int(board.is_en_passant(move))
    return VALUE[victim] + (VALUE[move.promotion] - 1 if move.promotion else 0)


def forcing_gain(board, depth, alpha, beta, budget):
    """Bounded material swing over captures, promotions and forced evasions."""
    checked = board.is_check()
    if not depth or budget[0] <= 0:
        return 0
    best = -100 if checked else 0
    if best >= beta:
        return best
    alpha = max(alpha, best)
    if checked:
        replies = list(board.legal_moves)
    else:
        targets = board.occupied_co[not board.turn]
        if board.ep_square is not None:
            targets |= chess.BB_SQUARES[board.ep_square]
        penultimate = chess.BB_RANK_7 if board.turn else chess.BB_RANK_2
        if board.pawns & board.occupied_co[board.turn] & penultimate:
            targets |= chess.BB_RANK_8 if board.turn else chess.BB_RANK_1
        replies = list(board.generate_legal_moves(to_mask=targets))
    replies.sort(key=lambda m: 16 * material_gain(board, m) - VALUE[board.piece_type_at(m.from_square)],
                 reverse=True)
    for move in replies:
        if budget[0] <= 0:
            # An unexplored evasion could save the piece.
            return max(best, 0)
        budget[0] -= 1
        taken = material_gain(board, move)
        board.push(move)
        try:
            score = taken - forcing_gain(board, depth - 1, taken - beta, taken - alpha, budget)
        finally:
            board.pop()
        best = max(best, score)
        if best >= beta:
            break
        alpha = max(alpha, best)
    return best


def tactical_balance(board, move):
    """Allow an intermediate check or a capture elsewhere in an exchange."""
    gain = material_gain(board, move)
    board.push(move)
    try:
        return gain - forcing_gain(board, 4, -100, 100, [64])
    finally:
        board.pop()


def fork_risk(board):
    """Estimate threats from safe knight and pawn forks on the next turn."""
    side = board.turn
    own = board.occupied_co[side]
    targets = board.occupied_co[not side] & ~board.pawns
    if targets.bit_count() < 2:
        return 0
    worst = 0
    for move in board.generate_legal_moves(from_mask=own & (board.knights | board.pawns)):
        if move.promotion:
            continue
        sq = move.to_square
        knight = board.piece_type_at(move.from_square) == chess.KNIGHT
        attacks = chess.BB_KNIGHT_ATTACKS[sq] if knight else chess.BB_PAWN_ATTACKS[side][sq]
        hits = attacks & targets
        if hits.bit_count() < 2:
            continue
        board.push(move)
        try:
            if any(board.generate_legal_captures(to_mask=chess.BB_SQUARES[sq])):
                continue
            cost = 3 if knight else 1
            values = [VALUE[board.piece_type_at(t)] - (cost if board.is_attacked_by(not side, t) else 0)
                      for t in chess.scan_forward(hits)]
            worst = max(worst, sorted(values)[-2])
        finally:
            board.pop()
    return worst


def purpose(board, move, balance):
    """Favor development, active pieces and follow-through in comparable positions."""
    side = board.turn
    a, b = move.from_square, move.to_square
    piece = board.piece_type_at(a)
    early = board.ply() < 24
    score = 0.
    if early:
        home = 0 if side else 7
        if board.is_castling(move):
            score += .5
        elif piece in (chess.KNIGHT, chess.BISHOP) and a // 8 == home:
            score += .35
        elif piece == chess.KING and not board.is_check():
            score -= .6
    capture = board.is_capture(move)
    recapture = capture and board.move_stack and board.peek().to_square == b
    if not capture and not board.is_check() and len(board.move_stack) >= 2:
        last = board.move_stack[-2]
        if (a == last.to_square and b == last.from_square
                and not board.is_attacked_by(not side, a) and not board.gives_check(move)):
            score -= .5
    passed = pawn_shape(board, side)[2] if piece == chess.PAWN else 0
    old = board.attacks_mask(a)
    king = board.king(side)
    shield = chess.BB_KING_ATTACKS[king]
    sheltered = king % 8 in (0, 1, 2, 6, 7) and board.queens & board.occupied_co[not side]
    if sheltered and piece == chess.PAWN and chess.BB_SQUARES[a] & shield and not recapture:
        score -= .65
    if piece == chess.KING and sheltered and not board.is_check() and not capture:
        score -= .45
    board.push(move)
    try:
        if capture and not recapture and balance == 0 and not board.is_check():
            score -= .65
        if piece in (chess.KNIGHT, chess.BISHOP, chess.ROOK):
            attacks = board.attacks_mask(b)
            score += .055 * (attacks.bit_count() - old.bit_count())
            zone = chess.BB_KING_ATTACKS[board.king(not side)]
            score += .14 * ((attacks & zone).bit_count() - (old & zone).bit_count())
        if board.is_check() and not capture and balance == 0:
            score -= .22
        if piece == chess.PAWN and board.occupied.bit_count() <= 14:
            progress = pawn_shape(board, side)[2]
            score += min(1., (progress - passed) * 4)
        if sheltered and piece != chess.KING:
            # Give a defender credit for covering holes next to its king.
            holes = shield & ~board.occupied_co[side]
            score += .15 * ((board.attacks_mask(b) & holes).bit_count()
                            - (old & holes).bit_count())
        score -= min(3., fork_risk(board) * .85)
    finally:
        board.pop()
    return score


def tactical_choices(board, moves, p, remaining):
    """Keep the learned ordering for sound alternatives and screen tactical outliers."""
    if __package__:
        from .practice_rules import allows_mate
    else:
        from practice_rules import allows_mate
    if board.ply() < 2 and board.occupied.bit_count() == 32 and board.root().fen() == chess.STARTING_FEN:
        return p
    order = np.argsort(-p)
    mates = np.zeros_like(p)
    for i in order:
        if board.gives_check(moves[i]):
            board.push(moves[i])
            try:
                if board.is_checkmate():
                    mates[i] = p[i]
            finally:
                board.pop()
    if mates.any():
        return mates / mates.sum()
    # Do not let a large number of individually unlikely moves dominate sampling.
    weights = np.zeros_like(p)
    viable = False
    focus = .7 + .3 * min(1., remaining / .25)
    for rank, i in enumerate(order):
        outside = viable and (rank >= 10 or p[i] < p[order[0]] * .035)
        if outside:
            # A rare capture may win material even when the network overlooks it.
            if not (moves[i].promotion or material_gain(board, moves[i]) >= 3):
                continue
        if not p[i] or allows_mate(board, moves[i]):
            continue
        balance = tactical_balance(board, moves[i])
        if outside and balance < 2:
            continue
        # Preserve some risk in the scramble. Reward clear material wins only.
        viable |= balance >= -1
        adjustment = min(2., max(0., balance - 1) * .55) + max(-7., min(0., balance) * 1.65)
        adjustment += purpose(board, moves[i], balance)
        if board.ply() >= 16 and balance == 0 and not board.is_check():
            move = moves[i]
            recapture = board.move_stack and move.to_square == board.peek().to_square
            if board.is_capture(move) and not recapture:
                adjustment -= .15
            elif board.gives_check(move) and not board.is_capture(move):
                adjustment -= .18
        # Trust a clear preference more when time permits.
        confidence = min(1., max(0., p[order[0]] - .35) * 2) if board.ply() >= 10 else 0.
        prior = p[i]
        if balance >= 2:
            prior = max(prior, p[order[0]] * .12)
        if board.ply() >= 12:
            adjustment += min(3., max(0., balance - 1) * .9) - min(3., max(0., -balance) * .8)
            confidence += .45
            if balance == 0 and not board.is_check() and board.gives_check(moves[i]):
                adjustment -= .3
        weights[i] = prior ** (1 + .75 * confidence * focus) * np.exp(focus * adjustment)
    return weights / weights.sum() if weights.any() else p


class BulletNet:
    def __init__(self, path):
        import onnxruntime as ort
        self.continuations = json.loads(Path(path).with_name('continuations.json').read_text())
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1

        def load(model, width):
            session = ort.InferenceSession(str(model), options, providers=['CPUExecutionProvider'])
            if session.get_inputs()[0].shape[-1] != width:
                raise ValueError(f'Bullet feature layout does not match {model}')
            return session

        self.net = load(path, FEATURES)
        self.tactical = load(Path(path).with_name('tactical.onnx'), TACTICAL_FEATURES)

    @staticmethod
    def probabilities(session, features):
        scores = session.run(None, {'features': features})[0][:, 0].astype(np.float64)
        p = np.exp(scores - scores.max())
        return p / p.sum()

    def policy(self, board, remaining, *, include_raw=False, preparing=False):
        # No model or search work on a forced evasion, including previews.
        if board.is_check():
            evasions = list(board.legal_moves)
            if len(evasions) == 1:
                return (evasions, np.ones(1), np.ones(1)) if include_raw else (evasions, np.ones(1))
        moves, x = describe(board, remaining)
        if not moves:
            raise ValueError('No legal moves')
        # Preserve the v3 shortlist and its material screening. The v4 model
        # only allocates probability among close moves after the review.
        p = self.probabilities(self.tactical, x[:, :TACTICAL_FEATURES])
        raw = None
        if include_raw:
            # Preview branches retain the previous policy and skip the second inference.
            raw = p.copy() if preparing else self.probabilities(self.net, x)
        if board.ply() < 16:
            counts = self.continuations.get(' '.join(board.fen().split()[:4]))
            if counts:
                # Small samples should only nudge the network. Even on familiar
                # boards every legal alternative remains available for screening.
                prior = np.array([counts.get(m.uci(), 0) for m in moves], dtype=float)
                n = prior.sum()
                if n:
                    mix = min(.85, n / (n + 10))
                    p = (1 - mix) * p + mix * prior / n
        if bullet_endings.supported(board):
            p = bullet_endings.technique(board, moves, p)
            return (moves, p, raw) if include_raw else (moves, p)
        p = finish_ending(board, moves, p)
        if board.occupied_co[not board.turn].bit_count() == 1 and (
                board.occupied_co[board.turn] & (board.rooks | board.queens)):
            return (moves, p, raw) if include_raw else (moves, p)
        p = tactical_choices(board, moves, p, remaining)
        if board.ply() >= 16 and remaining > .08:
            if __package__:
                from .practice_rules import plan_weights
            else:
                from practice_rules import plan_weights
            # Follow through on weak pawn targets and support passed pawns.
            p = plan_weights(board, moves, p, p >= p.max() * .28,
                             1. + min(.55, remaining - .08))
        return (moves, p, raw) if include_raw else (moves, p)
