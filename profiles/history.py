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
