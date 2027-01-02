"""Server-owned Play Bots plans. Each frame binds a move to exact board states."""
import random
import time

import chess
from fastapi import HTTPException

from . import chrome_openings, prepared
from .players import PLAYERS, chrome_policy, opening_history, book_key, repertoire, opening_weights
from .toby_style import VALUES

MAX_EDGES = 1800
# Speculative draws must not advance the normal turn selector's RNG.
_PREVIEW_RANDOM = random.Random()


def frame(positions, kind, move, **extra):
    # Browsers report both raw and legal-only en passant FENs.
    fens = set()
    for b in positions:
        fens.add(b.fen())
        if b.ep_square is not None:
            fens.add(b.fen(en_passant="fen"))
    return dict(kind=kind, move=move.uci(), positions=sorted(fens), **extra)


def finished(b):
    return (b.is_insufficient_material() or b.halfmove_clock >= 100
            or b.is_repetition(3) or not any(b.legal_moves))


def step(board, move):
    child = board.copy(stack=min(board.halfmove_clock + 1, len(board.move_stack)))
    child.push(move)
    return child


def expand(frontier, budget, deadline=None):
    turns = []
    for board in frontier:
        if finished(board):
            return []
        for m in board.legal_moves:
            if len(turns) >= budget or (deadline and time.monotonic() >= deadline):
                return []
            child = step(board, m)
            if finished(child):
                return []
            turns.append(child)
    return turns


def sound(turn, move, after):
    """Allow defended exchanges. Reject stalemate, immediate mate and loose material."""
    if after.is_checkmate():
        return True
    if after.is_stalemate():
        return False
    gain = VALUES[turn.piece_type_at(move.to_square) or int(turn.is_en_passant(move))]
    if move.promotion:
        gain += VALUES[move.promotion] - VALUES[chess.PAWN]
    # A bare king can capture but cannot check or promote. Avoid scanning
    # every quiet king step again on long pawn-race branches.
    bare = after.occupied_co[after.turn].bit_count() == 1
    replies = after.generate_legal_captures() if bare else after.legal_moves
    for reply in replies:
        if reply.promotion:
            return False
        if after.is_capture(reply):
            loss = VALUES[after.piece_type_at(reply.to_square) or chess.PAWN] - gain
            if loss > 0 and (reply.to_square == move.to_square or loss > VALUES[chess.PAWN]):
                if VALUES[after.piece_type_at(reply.from_square)] < loss and after.piece_type_at(reply.from_square) != chess.KING:
                    return False
                counter = step(after, reply)
                if not any(counter.generate_legal_captures(to_mask=chess.BB_SQUARES[reply.to_square])):
                    return False
        if not bare and after.gives_check(reply) and step(after, reply).is_checkmate():
            return False
    return True


def prove(turns, move, auto=False, deadline=None):
    if not turns or not all(b.is_legal(move) for b in turns):
        return []
    next_boards = []
    verified = set()
    for b in turns:
        if deadline and time.monotonic() >= deadline:
            return []
        after = step(b, move)
        # A reset removes repetition dependencies. Reuse an identical proof
        # only when the captured material is also the same.
        if after.halfmove_clock == 0:
            key = (after.fen(), b.piece_type_at(move.to_square), b.is_en_passant(move))
            if key in verified:
                continue
            verified.add(key)
        if auto and not sound(b, move, after):
            return []
        next_boards.append(after)
    return next_boards


def manual_plan(req, board):
    try:
        moves = [chess.Move.from_uci(token) for token in req.plan_moves]
    except ValueError as exc:
        raise HTTPException(422, "Invalid move") from exc
    mine = req.side == ('w' if board.turn else 'b')
    frames = []
    if not moves:
        raise HTTPException(422, "Enter a move")
    if req.plan_mode == 'line':
        if len(moves) % 2 != int(mine):
            raise HTTPException(422, "End the line with your move")
        for i, move in enumerate(moves):
            if finished(board) or not board.is_legal(move):
                raise HTTPException(422, 'Illegal continuation at ' + move.uci())
            if mine:
                frames.append(frame([board], 'play', move))
            else:
                frames.append(frame([board], 'white', moves[i+1], trigger=move.uci()))
            board = step(board, move)
            mine = not mine
        return frames
    if len(moves) > 6:
        raise HTTPException(422, "Queue up to six moves")
    if mine:
        move = moves.pop(0)
        if not board.is_legal(move):
            raise HTTPException(422, "Illegal first move")
        frames.append(frame([board], 'play', move))
        board = step(board, move)
    frontier = [board]
    budget = MAX_EDGES
    for move in moves:
        turns = expand(frontier, budget)
        after = prove(turns, move)
        if not after:
            raise HTTPException(422, 'Cannot guarantee ' + move.uci() + ' against all replies. Shorten the queue.')
        frames.extend((frame(frontier, 'red', move), frame(turns, 'play', move)))
        frontier = after
        budget -= len(turns)
    return frames


def forecast(board, data, clock, book_lookup=None):
    candidate = prepared.anticipate(board, clock)
    if candidate:
        return candidate[0]
    if book_lookup is None:
        entry = repertoire(data, board)
        if entry:
            return max(board.legal_moves, key=lambda m: entry[1].get(m.uci(), 0))
    else:
        legal = list(board.legal_moves)
        entry = book_lookup(board, legal, None)
        if entry:
            return max(zip(legal, entry[1]), key=lambda pair: pair[1])[0]
    tactic = prepared.tactical_trigger(board)
    if tactic:
        return tactic[0]
    # Fallback projection only. Never use this ranking to select our move.
    king = board.king(not board.turn)
    def score(m):
        return (bool(m.promotion), board.is_capture(m), board.gives_check(m),
                -chess.square_distance(m.to_square, king))
    return max(board.legal_moves, key=score)


def compatible(data, turns, move, recent, *, book_lookup=None, parent=None):
    for turn in turns:
        if book_lookup is not None:
            # The opening check needs the complete causal prefix, unlike the
            # truncated stack used solely for geometric proof. This branch is
            # only the first projected reply from the current parent.
            full = parent.copy()
            if not turn.move_stack or not full.is_legal(turn.peek()):
                return False
            full.push(turn.peek())
            if full.fen() != turn.fen():
                return False
            legal = list(full.legal_moves)
            entry = book_lookup(full, legal, recent.get(book_key(full)))
            if entry and entry[1][legal.index(move)] <= 0:
                return False
        else:
            entry = repertoire(data, turn)
            if entry:
                legal = list(turn.legal_moves)
                weights = opening_weights(turn, legal, entry[1], recent.get(book_key(turn)))
                if weights[legal.index(move)] <= 0:
                    return False
    return True


def hurry(req):
    # Rapid also gets a fast queue when the clock is running out.
    ms = req.preview_clock_ms if req.preview_clock_ms is not None else req.clock_ms
    return req.time_control == 'bullet' or (ms is not None and ms <= 15000)


def priority(turn, move, last, profile):
    """Rank practical ideas. Qualification still requires proof on every branch."""
    src, dst = move.from_square, move.to_square
    piece = turn.piece_type_at(src)
    gain = VALUES[turn.piece_type_at(dst) or int(turn.is_en_passant(move))]
    score = 12 * gain
    child = step(turn, move)
    if child.is_check():
        if child.is_checkmate():
            return 10000
        score += 6 if profile == 'tal' else 4
    if piece == chess.PAWN:
        rank = chess.square_rank(dst) if turn.turn else 7-chess.square_rank(dst)
        score += 4 + 2 * rank + (8 if last == src else 0)
        if move.promotion:
            score += 90 if move.promotion == chess.QUEEN else -30
    elif piece == chess.KING:
        # Chase enemy pawns, escort friendly ones and approach a bare king.
        targets = turn.pawns or chess.BB_SQUARES[turn.king(not turn.turn)]
        def distance(square):
            return min(chess.square_distance(square, t) for t in chess.scan_forward(targets))
        score += 5 * (distance(src) - distance(dst))
        score += 3 - min(chess.square_distance(dst, c) for c in chess.SquareSet(chess.BB_CENTER))
    else:
        attacked = child.attacks_mask(dst) & child.occupied_co[child.turn]
        score += max((VALUES[child.piece_type_at(t)] for t in chess.scan_forward(attacked)), default=0)
        if piece == chess.ROOK and chess.square_rank(dst) == (6 if turn.turn else 1):
            score += 3
    return score


def red_step(frontier, budget, data, req, frames, deadline, preferred=()):
    """Intersect legal moves first. A timeout discards the incomplete step."""
    turns = expand(frontier, budget, deadline)
    if not turns:
        return None
    blocked = {f['move'][:2] for f in frames}
    # Start with a check evasion if one exists. Reduce wasted legality probes.
    pivot = next((t for t in turns if t.is_check()), turns[0])
    possible = []
    for move in pivot.legal_moves:
        if time.monotonic() >= deadline:
            return None
        if move.uci()[2:4] in blocked or move.promotion not in (None, chess.QUEEN):
            continue
        if all(t.is_legal(move) for t in turns):
            possible.append(move)
    last = chess.Move.from_uci(frames[-1]['move']).to_square if frames else None
    possible.sort(key=lambda m:priority(pivot, m, last, req.personality), reverse=True)
    order = [m for m in possible if pivot.gives_check(m) and step(pivot,m).is_checkmate()]
    order.extend(m for m in preferred if m in possible)
    for move in dict.fromkeys(order + possible):
        if time.monotonic() >= deadline:
            break
        after = prove(turns, move, auto=True, deadline=deadline)
        if after and compatible(data, turns, move, getattr(req, "past_openings", {})):
            return move, turns, after
    return None


def red_queue(data, req, board, deadline, preferred=(), depth=6):
    frames, frontier, budget = [], [board], MAX_EDGES
    for _ in range(depth):
        if time.monotonic() >= deadline:
            break
        result = red_step(frontier, budget, data, req, frames, deadline, preferred)
        if not result:
            break
        move, turns, after = result
        frames.extend((frame(frontier, 'red', move), frame(turns, 'play', move)))
        budget -= len(turns)
        frontier, preferred = after, ()
        if move.promotion or budget < len(frontier):
            break
    return frames


def amber_step(data, req, board, deadline, preferred):
    """Cover likely opportunities without accepting a known bad execution.

    Counts are legal reply counts, not a probability estimate. A move that
    fails the tactical screen on even one playable branch is disqualified.
    """
    moves = list(board.legal_moves)
    candidates = {}
    for reply in moves:
        if time.monotonic() >= deadline:
            return None
        turn = step(board, reply)
        if finished(turn):
            continue
        for move in turn.legal_moves:
            if move.promotion in (None, chess.QUEEN):
                candidates.setdefault(move, []).append(turn)
    ranked = []
    for move, turns in candidates.items():
        if time.monotonic() >= deadline:
            return None
        # A red move must never be downgraded because a proof timed out.
        if len(turns) == len(moves):
            continue
        dst = move.to_square
        # A true recapture may work against only one reply. The original
        # friendly occupant prevents it from firing on an unrelated move.
        recapture = board.color_at(dst) == (not board.turn) and all(
            t.peek().to_square == dst and t.is_capture(move) for t in turns)
        if not recapture and len(turns) * 2 < len(moves):
            continue
        # Reward broad coverage and active play. A one-off capture on a
        # usually empty square must not dominate every other continuation.
        score = 50 * len(turns) / len(moves)
        score += min(20, priority(turns[0], move, None, req.personality))
        score += 12 * (move in preferred) + 10 * recapture
        ranked.append((score, move, turns, recapture))
    for _, move, turns, recapture in sorted(ranked, key=lambda x: -x[0]):
        if time.monotonic() >= deadline:
            break
        after = prove(turns, move, auto=True, deadline=deadline)
        if after and compatible(data, turns, move, getattr(req, 'past_openings', {})):
            hint = frame([board], 'amber', move, covered=len(turns), total=len(moves),
                         recapture=recapture)
            return [hint, frame(turns, 'play', move)], after, move
    return None


def endgame_queue(data, req, board, deadline, preferred=(), depth=6):
    frames = red_queue(data, req, board, deadline, preferred, depth)
    if frames or not req.speculative_endgames or time.monotonic() >= deadline:
        return frames
    result = amber_step(data, req, board, deadline, preferred)
    if not result:
        return []
    frames, frontier, move = result
    # Extra arrows depend on the first premove executing. Only continue
    # the same pawn, with a universal proof on the surviving branches.
    if board.piece_type_at(move.from_square) != chess.PAWN or move.promotion:
        return frames
    budget = MAX_EDGES - frames[0]['total']
    for _ in range(1, min(3, depth)):
        if time.monotonic() >= deadline:
            break
        turns = expand(frontier, budget, deadline)
        if not turns:
            break
        pushes = [m for m in turns[0].legal_moves if m.from_square == move.to_square
                  and m.promotion in (None, chess.QUEEN) and not turns[0].is_capture(m)]
        if not pushes:
            break
        move = max(pushes, key=lambda m: abs(m.to_square-m.from_square))
        after = prove(turns, move, auto=True, deadline=deadline)
        if not after or not compatible(data, turns, move, getattr(req, 'past_openings', {})):
            break
        # Once the preceding step actually ran these become red on the
        # next opponent turn. The client colors the unplayed chain amber.
        frames.extend((frame(frontier, 'red', move), frame(turns, 'play', move)))
        budget -= len(turns)
        frontier = after
        if move.promotion:
            break
    return frames


def ahead(players, req, board, uci):
    """Only after the live selection. Send exact successors for prefetching."""
    if board.occupied.bit_count() > 15 or not req.plan_ahead or not req.instant_book or req.side != ('w' if board.turn else 'b'):
        return None
    child = board.copy()
    child.push_uci(uci)
    if child.occupied.bit_count() > 14 or finished(child):
        return None
    positions = sorted({child.fen(), child.fen(en_passant="fen")})
    frames = []
    if not chrome_policy(req) and hurry(req) and child.ply() >= 40:
        # No model call on the live path. Return at most one fully checked
        # step now. Deeper work runs independently via /premoves.
        data = players.profiles[PLAYERS[req.personality]]
        frames = endgame_queue(data, req, child, time.monotonic()+.008, depth=1)
    return dict(positions=positions, frames=frames)


def build(players, req, board):
    if req.plan_mode != 'auto':
        return manual_plan(req, board)
    if req.plan_moves or req.side != ('b' if board.turn else 'w'):
        raise HTTPException(422, "Expected the computer to move")
    profile, control = req.personality, req.time_control
    data = players.profiles[PLAYERS[profile]]
    clock = req.clock_ms / 1000 if req.clock_ms is not None else None
    other = req.opponent_clock_ms / 1000 if req.opponent_clock_ms is not None else None
    base = (req.initial_clock_ms or (60000 if control == 'bullet' else 600000))/1000
    board = opening_history(board)
    ending = board.occupied.bit_count() <= 14
    # Chrome automatic hints should reflect the chosen profile. A legal
    # geometry-only fallback is not the same as a Toby policy choice.
    geometric = ending and not chrome_policy(req)
    if finished(board):
        return []
    fast = geometric and (hurry(req) or players.bullet.busy.is_set())
    if fast:
        frames = endgame_queue(data, req, board, time.monotonic()+.2)
        if frames:
            return frames
    if players.bullet.busy.is_set():
        return []
    book_lookup = None
    if board.ply() < 40 and chrome_openings.enabled(profile, control, base, 0, extension=chrome_policy(req)):
        def book_lookup(turn, legal, previous):
            return players.opening_selection(profile, turn, legal, base=base, control=control,
                                             previous=previous, extension=True)
    trigger = forecast(board, data, clock, book_lookup)
    projected = board.copy()
    projected.push(trigger)
    if finished(projected):
        if geometric and not fast and req.speculative_endgames:
            return endgame_queue(data, req, board, time.monotonic()+.2)
        return []
    legal = list(projected.legal_moves)
    if len(legal) == 1:
        moves, weights, count = legal, [1.], 0
    else:
        try:
            moves, weights, count = players._distribution(
                profile, projected, clock=clock, base=base, control=control,
                opponent_clock=other, previous=req.past_openings.get(book_key(projected)),
                speculative=True, extension=chrome_policy(req))
        except HTTPException:
            if geometric and not fast:
                return endgame_queue(data, req, board, time.monotonic()+.2)
            return []
    choice = _PREVIEW_RANDOM.choices(moves, weights=weights)[0]
    if geometric:
        ranked = sorted(zip(moves, weights), key=lambda x:-x[1])
        if not count:
            choice = ranked[0][0]
        if not fast:
            preferred = [m for m,w in ranked if w >= .08*ranked[0][1]]
            frames = endgame_queue(data, req, board, time.monotonic()+.24, preferred)
            if frames:
                return frames
    elif not ending:
        turns = expand([board], MAX_EDGES)
        if prove(turns, choice, auto=True) and compatible(data, turns, choice, req.past_openings,
                                                                  book_lookup=book_lookup, parent=board):
            return [frame([board], 'red', choice), frame(turns, 'play', choice)]
    return [frame([board], 'white', choice, trigger=trigger.uci()), frame([projected], 'play', choice)]
