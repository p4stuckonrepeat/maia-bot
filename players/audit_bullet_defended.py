"""Fixed conversion starts with an active enemy pawn. See BULLET.md."""
import random
from statistics import median
import sys
from pathlib import Path

import chess


STARTS = (
    '8/8/7p/5K2/2k3P1/4Q2P/8/8 w - - 9 68',
    '8/8/6p1/5K2/2k3P1/4Q2P/8/8 w - - 0 62',
    '8/8/8/2k4p/6P1/7R/5K2/8 w - - 0 54',
    '8/8/5k2/8/1P6/6p1/5K2/6R1 w - - 0 51',
)


def conversion(fen, seed):
    h = History(chess.Board(fen))
    b = h.board
    assert b.is_valid()
    defender = random.Random(seed)
    player.rng.seed(seed)

    def resist(move):
        rank, file = divmod(move.to_square,8)
        return (b.gives_check(move) and bool(move.promotion), bool(move.promotion),
                b.is_capture(move), b.piece_type_at(move.from_square)==chess.PAWN,
                min(rank,file,7-rank,7-file),chess.square_distance(move.to_square,b.king(True)),
                defender.random())

    for ply in range(60):
        if b.is_game_over(claim_draw=True):
            return ply//2+1 if b.is_checkmate() and not b.turn else None
        if b.turn:
            move, _ = player.choose(h, clock=5,base=60,practice=True)
        else:
            move = max(b.legal_moves,key=resist)
        h.push(move)
    return None


if __name__ == '__main__':
    sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
    from src.bot import Bot,History
    player = Bot('caruana',1)
    for position in STARTS:
        results = [conversion(position,i) for i in range(8)]
        wins = [v for v in results if v]
        print(position,results,len(wins),median(wins) if wins else None,flush=True)
