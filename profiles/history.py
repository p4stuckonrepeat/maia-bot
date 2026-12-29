"""Preserve the final eight positions consumed by the pinned Maia encoder."""
import chess

HISTORY_BOARDS = 8
HISTORY_PLIES = HISTORY_BOARDS - 1
History = tuple[str, tuple[str, ...]]


def history_for_board(board: chess.Board) -> History:
    if board.chess960 or board.uci_variant != "chess":
        raise ValueError("Standard chess only")
    recent = board.copy(stack=HISTORY_PLIES)
    return recent.root().fen(), tuple(move.uci() for move in recent.move_stack)


def position_history(fen: str, history: History | None):
    current = chess.Board(fen)
    if not current.is_valid():
        raise ValueError("Invalid position FEN")
    if history is None:
        return current, (current,)
    root_fen, moves = history
    if len(moves) > HISTORY_PLIES:
        raise ValueError("At most seven prior plies are supported")
    replay = chess.Board(root_fen)
    if not replay.is_valid():
        raise ValueError("Invalid history root FEN")
    boards = [replay.copy(stack=False)]
    for uci in moves:
        move = replay.parse_uci(uci)
        if not move:
            raise ValueError("Null moves are not supported in history")
        replay.push(move)
        boards.append(replay.copy(stack=False))
    if replay.fen() != current.fen():
        raise ValueError("History does not reach the requested FEN")
    return current, tuple(boards)


def replay_position(root_fen: str, moves) -> chess.Board:
    board = chess.Board(root_fen)
    if not board.is_valid():
        raise ValueError("Invalid history root FEN")
    for uci in moves:
        if board.is_game_over():
            raise ValueError("Moves continue after the game ended")
        move = board.parse_uci(uci)
        if not move:
            raise ValueError("Null moves are not supported in history")
        board.push(move)
    return board


def connect_turns(previous: chess.Board, current: chess.Board) -> chess.Board:
    """Recover a unique legal pair of plies between observed same-side turns.

    An arrow may be ignored. Infer both moves from the boards, never from a
    suggested continuation. Compare rights, en passant and both counters too.
    """
    if previous.turn != current.turn or current.ply() != previous.ply() + 2:
        return current
    side = previous.turn
    # Both moves vacate a friendly square. Filtering on the source
    # handles castling and recaptures on originally occupied squares.
    departed = previous.occupied_co[side] & ~current.occupied_co[side]
    reply_sources = previous.occupied_co[not side] & ~current.occupied_co[not side]
    if not departed or not reply_sources:
        return current
    trial = previous.copy(stack=HISTORY_PLIES - 2)
    result = None
    target = current.fen()
    for first in list(trial.generate_legal_moves(from_mask=departed)):
        trial.push(first)
        for second in list(trial.generate_legal_moves(from_mask=reply_sources)):
            trial.push(second)
            if trial.occupied == current.occupied and trial.fen() == target:
                if result is not None:
                    return current
                result = trial.copy()
            trial.pop()
        trial.pop()
    return result if result is not None else current


def observed_link(before: chess.Board, after: chess.Board):
    """Match one observed transition. Never use an engine prediction to fill a gap."""
    gap = after.ply() - before.ply()
    if gap not in (1, 2) or before.is_game_over():
        return None
    if gap == 2:
        # Use the pair only. connect_turns normally retains a short encoder
        # window, but the caller replays the entire observed game below.
        pair = connect_turns(before, after)
        if len(pair.move_stack) != 2:
            return None
        return tuple(pair.move_stack)
    departed = before.occupied_co[before.turn] & ~after.occupied_co[before.turn]
    result = None
    target = after.fen()
    for move in list(before.generate_legal_moves(from_mask=departed)):
        before.push(move)
        try:
            if before.occupied == after.occupied and before.fen() == target:
                if result is not None:
                    return None
                result = (move,)
        finally:
            before.pop()
    return result


def reconstruct(observed, current, limit=600):
    """Recover the verified suffix ending at current, including missed premoves.

    Snapshots are supplied per request, so rotating between Fly replicas cannot
    change the available context. Work backwards to keep the newest reliable
    history. Each link must agree on rights, counters and legal en passant.
    """
    end = current.ply()
    positions = {}
    for fen in observed:
        if len(fen.split()) != 6:
            continue
        try:
            b = chess.Board(fen)
        except ValueError:
            continue
        if b.is_valid() and end-limit <= b.ply() < end:
            positions[b.ply()] = b
    cursor = current
    links = []
    while cursor.ply() > 0:
        for gap in (1, 2):
            prior = positions.get(cursor.ply()-gap)
            if prior is None:
                continue
            link = observed_link(prior, cursor)
            if link:
                links.append(link)
                cursor = prior
                break
        else:
            break
    board = cursor.copy(stack=False)
    for link in reversed(links):
        for move in link:
            if board.is_game_over() or not board.is_legal(move):
                raise ValueError("Invalid reconstructed history")
            board.push(move)
    if board.fen() != current.fen():
        raise ValueError("History does not reach the current board")
    return board
