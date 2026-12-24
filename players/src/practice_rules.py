"""Small profile-specific decisions for local practice."""
import math
import chess

def finish_mate(board: chess.Board, selected: chess.Move) -> chess.Move:
    """Finish an available mate in one. Preserve the selected move if it mates."""
    for move in [selected]+[m for m in board.legal_moves if m!=selected]:
        if not board.gives_check(move):
            continue
        board.push(move)
        try:
            if board.is_checkmate():
                return move
        finally:
            board.pop()
    return selected

def bullet_tail(seconds: float, base: float, clock: float) -> float:
    """Compress only upper-tail delays; reserve more time in the final quarter."""
    unit=base/60
    knee=unit*(1 if clock<base/4 else 2)
    if seconds<=knee:
        return seconds
    return knee + unit*math.log1p((seconds-knee)/unit)
