"""Estimate material available on the destination square, allowing recaptures."""
import chess
VALUE = [0,1,3,3,5,9,100]

def exchange(board, square, depth=6):
    victim=board.piece_type_at(square)
    if not depth or not victim or victim==chess.KING:
        return 0
    best=0
    for capture in list(board.generate_legal_captures(to_mask=chess.BB_SQUARES[square])):
        board.push(capture)
        try:
            net=VALUE[victim]-exchange(board,square,depth-1)
            best=max(best,net)
        finally:
            board.pop()
    return best

def sacrifice(board,move):
    """Exclude promotions and checks are allowed. A two-pawn net offer need not be intentional."""
    if move.promotion or board.is_castling(move):
        return False
    gain=1 if board.is_en_passant(move) else VALUE[board.piece_type_at(move.to_square) or 0]
    board.push(move)
    try:
        return exchange(board,move.to_square)-gain>=2
    finally:
        board.pop()
