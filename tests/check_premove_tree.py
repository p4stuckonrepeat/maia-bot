"""Cross-check the real userscript queue with python-chess, offline."""
from collections import Counter
import json
from pathlib import Path
import random
import subprocess

import chess

SCRIPT = (Path(__file__).resolve().parents[1] / "hiraku.user.js").read_text()


def run_js(items):
    def section(start, end):
        return SCRIPT[SCRIPT.index(start):SCRIPT.index(end, SCRIPT.index(start))]

    program = ("const FILES='abcdefgh';\n" + section("  const opp = c", "  let previous;")
               + section("  function queueStep(", "  let queue=null") + """
const items=JSON.parse(require('fs').readFileSync(0,'utf8'));
console.log(JSON.stringify(items.map(([state,tokens])=>{
  const start=performance.now();
  const result=proveQueue(state,tokens);
  return [result,performance.now()-start,genMoves(state).map(uci).sort()];
})));
""")
    cases = []
    for board, tokens in items:
        pieces = [None]*64
        for sq, piece in board.piece_map().items():
            pieces[chess.square_mirror(sq)] = dict(c="w" if piece.color else "b", p=piece.symbol().lower())
        cases.append([dict(b=pieces, side="w" if board.turn else "b", castle=board.castling_xfen(),
                           ep=chess.square_mirror(board.ep_square) if board.ep_square is not None else None,
                           half=board.halfmove_clock), tokens])
    return json.loads(subprocess.check_output(["node", "-e", program], input=json.dumps(cases), text=True))


def verify(board, tokens):
    frontier = [board]
    edges = 0
    for token in tokens:
        next_states = {}
        for pos in frontier:
            assert not pos.is_game_over(), (pos.fen(), token)
            for reply in list(pos.legal_moves):
                pos.push(reply)
                assert not pos.is_game_over(), (pos.fen(), reply, token)
                move = chess.Move.from_uci(token)
                assert move in pos.legal_moves, (pos.fen(), reply, token)
                pos.push(move)
                next_states[pos.fen()] = pos.copy(stack=False)
                pos.pop()
                pos.pop()
                edges += 1
        frontier = list(next_states.values())
    return edges


def main():
    race = chess.Board("7k/8/8/P7/8/8/8/4K3 b - - 0 42")
    blocked = chess.Board("8/8/3k4/P7/8/8/8/4K3 b - - 0 42")
    ladder = chess.Board("8/8/8/7k/8/8/1R6/R3K3 b - - 0 45")
    items = [(race,None), (race.mirror(),None), (blocked,["a5a6","a6a7","a7a8q"]),
             (ladder,None), (chess.Board("7k/8/8/8/8/8/P7/7K b - - 0 42"), None),
             (chess.Board("r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 23"), ["e1g1"]),
             (chess.Board("7k/8/8/8/3p4/8/4P3/7K w - - 0 38"), ["d4e3"]),
             (chess.Board("7k/8/8/8/8/8/2p5/4K3 b - - 0 38"), ["e1d2"])]
    items.append((chess.Board("8/8/8/3K4/8/4Q3/2k5/2R5 b - - 8 88"), None))
    opening = chess.Board()
    opening.push_san("e4")
    mixed = chess.Board("6k1/p7/4P3/8/3n4/P5p1/5K2/8 w - - 0 43")
    items.extend([(opening, None), (opening.mirror(), None), (mixed, None),
                  (mixed.mirror(), None)])
    rng = random.Random(50)
    for _ in range(260):
        board = chess.Board(None)
        squares = rng.sample(range(8,56), 7)
        for sq, symbol in zip(squares, "KkP" + rng.choice(["","p","Pp","r","R","pnp","qr","Pb"])):
            board.set_piece_at(sq,chess.Piece.from_symbol(symbol))
        board.turn = False
        if board.is_valid() and not board.is_game_over():
            items.append((board if rng.randrange(2) else board.mirror(),None))
    b = chess.Board()
    for _ in range(150):
        if b.is_game_over():
            b = chess.Board()
        b.push(rng.choice(list(b.legal_moves)))
        items.append((b.copy(), ["g1f3"]))
    results = run_js(items)
    for i, (path, _, _) in enumerate(results[:8]):
        print(i, path)
    assert results[0][0] == ["a5a6","a6a7","a7a8q"]
    assert results[1][0] == ["a4a3","a3a2","a2a1q"]
    assert len(results[2][0]) < 3 and len(results[3][0]) >= 2
    assert not any(r[0] for r in results[5:8])
    assert results[8][0][:2] == ["d5d4","d4c4"]
    assert results[9][0] == ["g1f3"] and results[10][0] == ["g8f6"]
    assert all(len(results[i][0]) >= 2 for i in (11, 12))
    edges = 0
    for (board, _), (path, ms, moves) in zip(items, results, strict=True):
        assert moves == sorted(m.uci() for m in board.legal_moves), board.fen()
        edges += verify(board, path)
    times = sorted(r[1] for r in results)
    print(len(results), "positions", edges, "reply edges", Counter(len(r[0]) for r in results),
          "timing (ms) p95 and max", times[int(.95*len(times))], times[-1])


if __name__ == "__main__":
    main()
