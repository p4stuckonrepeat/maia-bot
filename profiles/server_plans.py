"""Server-owned Play Bots plans. Each frame binds a move to exact board states."""
import random
import time

import chess
from fastapi import HTTPException

from . import prepared
from .players import PLAYERS, opening_history, book_key, repertoire, opening_weights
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


def expand(frontier, budget):
    turns = []
    for board in frontier:
        if finished(board):
            return []
        for m in board.legal_moves:
            if len(turns) >= budget:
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
    for reply in after.legal_moves:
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
        if after.gives_check(reply) and step(after, reply).is_checkmate():
            return False
    return True


def prove(turns, move, auto=False):
    if not turns or not all(b.is_legal(move) for b in turns):
        return []
    next_boards = []
    for b in turns:
        after = step(b, move)
        if auto and not sound(b, move, after):
            return []
        next_boards.append(after)
    # A pawn move or capture resets repetition history. Identical successor
    # positions can then share a subtree without losing a draw branch.
    if all(b.halfmove_clock == 0 for b in next_boards):
        return list({b.fen(): b for b in next_boards}.values())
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


def forecast(board, data, clock):
    candidate = prepared.anticipate(board, clock)
    if candidate:
        return candidate[0]
    entry = repertoire(data, board)
    if entry:
        return max(board.legal_moves, key=lambda m: entry[1].get(m.uci(), 0))
    tactic = prepared.tactical_trigger(board)
    if tactic:
        return tactic[0]
    # Fallback projection only. Never use this ranking to select our move.
    king = board.king(not board.turn)
    def score(m):
        return (bool(m.promotion), board.is_capture(m), board.gives_check(m),
                -chess.square_distance(m.to_square, king))
    return max(board.legal_moves, key=score)


def compatible(data, turns, move, recent):
    for turn in turns:
        entry = repertoire(data, turn)
        if entry:
            legal = list(turn.legal_moves)
            weights = opening_weights(turn, legal, entry[1], recent.get(book_key(turn)))
            if weights[legal.index(move)] <= 0:
                return False
    return True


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
    frames, frontier, budget = [], [board], MAX_EDGES
    deadline = time.monotonic() + (.42 if control == 'bullet' else .85)
    for depth in range(6 if ending else 1):
        if players.bullet.busy.is_set() or finished(board):
            break
        trigger = forecast(board, data, clock)
        projected = board.copy()
        projected.push(trigger)
        if finished(projected):
            break
        previous = req.past_openings.get(book_key(projected))
        legal = list(projected.legal_moves)
        # Once the profile commits to a clear pawn sprint, continue that
        # exact pawn against a lone king. Each push still needs a full proof.
        sprint = []
        if depth and projected.occupied_co[not projected.turn].bit_count() == 1:
            last = chess.Move.from_uci(frames[-1]["move"]).to_square
            if projected.piece_type_at(last) == chess.PAWN:
                sprint = [m for m in legal if m.from_square == last
                          and m.promotion in (None, chess.QUEEN)]
        if depth and not sprint and time.monotonic() > deadline:
            break
        if sprint:
            moves, weights, count = [max(sprint, key=lambda m: abs(m.to_square-last))], [1.], 0
        elif len(legal) == 1:
            moves, weights, count = legal, [1.], 0
        else:
            try:
                moves, weights, count = players._distribution(
                    profile, projected, clock=clock, base=base, control=control,
                    opponent_clock=other, previous=previous, speculative=True)
            except HTTPException:
                break
        choice = _PREVIEW_RANDOM.choices(moves, weights=weights)[0]
        ranked = [choice]
        if ending and not count:
            # Search only meaningful alternatives from the actual profile.
            peak = max(weights)
            ranked = [m for m,w in sorted(zip(moves, weights), key=lambda x:-x[1]) if w >= .08*peak][:6]
            mates = [m for m in legal if projected.gives_check(m) and step(projected, m).is_checkmate()]
            ranked = list(dict.fromkeys(mates + ranked))
            choice = ranked[0]
        turns = expand(frontier, budget)
        for move in ranked:
            if any(f['move'][:2] == move.uci()[2:4] for f in frames):
                continue
            after = prove(turns, move, auto=True)
            if not after or not compatible(data, turns, move, req.past_openings):
                continue
            frames.extend((frame(frontier, 'red', move), frame(turns, 'play', move)))
            budget -= len(turns)
            frontier = after
            projected.push(move)
            board = projected
            break
        else:
            if not frames:
                frames.extend((frame([board], 'white', choice, trigger=trigger.uci()),
                               frame([projected], 'play', choice)))
            break
        if move.promotion:
            break
    return frames
