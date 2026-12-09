"""Generate valid, deterministic positions for a differential JS move audit."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import sys
import chess

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tal.v10_book import historical_choice


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--output", type=Path, required=True)
    a.add_argument("--cases", type=int, default=1200)
    args = a.parse_args()
    rng = random.Random(101001)
    examples = []
    book = json.loads((Path(__file__).resolve().parents[1]/'book-tal.json').read_text())
    board = chess.Board()
    for i in range(args.cases):
        if board.is_game_over() or board.ply() >= 180:
            board = chess.Board()
        examples.append(board.copy(stack=True))
        board.push(rng.choice(list(board.legal_moves)))
    for fen in ("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 8 20",
                "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 12",
                "7k/P7/8/8/8/8/8/7K w - - 2 50",
                "8/8/8/8/8/1k6/r7/K7 w - - 0 1",
                "7k/6Q1/6K1/8/8/8/8/8 b - - 0 1",
                "4k3/8/8/r4pPK/8/8/8/8 w - f6 0 20"):
        b = chess.Board(fen)
        assert b.is_valid(), fen
        examples.append(b)
    for line in ('e2e4 c7c5 g1f3 d7d6 d2d4 c5d4 f3d4 g8f6 b1c3 a7a6',
                 'd2d4 g8f6 c2c4 e7e6 b1c3 f8b4 e2e3 e8g8'):
        b=chess.Board()
        for u in line.split():
            b.push_uci(u)
            examples.append(b.copy(stack=True))
    rows = []
    for i,b in enumerate(examples):
        legal = list(b.legal_moves)
        mates = []
        for m in legal:
            if b.gives_check(m):
                b.push(m)
                if b.is_checkmate():
                    mates.append(m.uci())
                b.pop()
        seed=hashlib.sha256(('tal10-audit:'+str(i)).encode()).hexdigest()[:32]
        rows.append({"fen": b.fen(), "legal": sorted(m.uci() for m in legal), "mates": sorted(mates),
                     "initial_fen": b.root().fen(), "moves": [m.uci() for m in b.move_stack],
                     "repertoire_seed":seed,"book_choice": historical_choice(book,b,seed),
                     "automatic_terminal": b.is_game_over(claim_draw=False)})
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(json.dumps(rows, separators=(",", ":")))
    print(json.dumps({"cases": len(rows), "seed": 101001, "output": args.output.name}))


if __name__ == "__main__":
    main()
