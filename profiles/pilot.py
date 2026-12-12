"""Play color-reversed bot games. Nominal UCI opponents are not rating anchors."""
import os
import random
import sys
import time
import chess
import chess.engine
import chess.pgn
from profiles import server as api


def run(p, pipeline, path):
    target = max(api.TARGETS[p])
    nominal = api.TARGETS[p][target]
    opponent = chess.engine.SimpleEngine.popen_uci(os.getenv("STOCKFISH", "/usr/games/stockfish"))
    opponent.configure({"Threads": 1, "Hash": 16, "UCI_LimitStrength": True, "UCI_Elo": nominal})
    try:
        with open(path, "w") as out:
            for color in (True, False):
                b = chess.Board()
                rng = random.Random(901 + int(color))
                game = chess.pgn.Game()
                node = game
                for m in "e2e4 e7e5 g1f3 b8c6 f1b5 a7a6".split():
                    node = node.add_variation(b.push_uci(m))
                name = f"{p}-{target}-{pipeline}"
                sf = f"Stockfish 17.1 UCI {nominal}"
                game.headers.update(Event="Untimed pilot", White=name if color else sf,
                                    Black=sf if color else name, TimeControl="-")
                fallback = turns = slow = 0
                while not b.is_game_over(claim_draw=True):
                    if b.turn == color:
                        req = api.Request(fen=b.fen(), personality=p, target_elo=target,
                                          pipeline_version=pipeline)
                        start = time.monotonic()
                        uci, _, count, _ = api.select(chess.Board(req.fen), req, rng)
                        slow += (time.monotonic()-start)*1000 > api.WINDOW[p][1]
                        fallback += count == 0
                        turns += 1
                        move = b.parse_uci(uci)
                    else:
                        move = opponent.play(b, chess.engine.Limit(time=.35 if p=="tal" else .1), game=game).move
                    b.push(move)
                    node = node.add_variation(move)
                    if b.ply() % 20 == 0:
                        print(name, color, b.ply(), flush=True)
                game.headers.update(Result=b.result(claim_draw=True), Fallback=str(fallback),
                                    Turns=str(turns), Slow=str(slow))
                print(game, file=out, end="\n\n", flush=True)
                print(game.headers, flush=True)
    finally:
        opponent.quit()
        if api.engine:
            api.engine.quit()


if __name__ == "__main__":
    run(*sys.argv[1:])
