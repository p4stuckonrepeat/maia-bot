"""Replay server queue frames offline. Set TOBY_DIR to the installed worker."""
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
import random
import sys

import chess
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from profiles.players import Players
from profiles.server_plans import build
from profiles.test_server_plans import request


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
    counts, edges = Counter(), 0
    random.seed(51)
    with ExitStack() as stack:
        players = Players(stack)
        for i, (board, manual) in enumerate(items):
            profile = "tal" if i % 2 else "hiraku"
            req = request(board, profile, plan_mode="queue" if manual else "auto",
                          plan_moves=manual or [])
            try:
                frames = build(players, req, board)
            except HTTPException as error:
                assert manual and error.status_code == 422
                counts["rejected"] += 1
                continue
            assert i not in (2, 5, 6, 7), "accepted unsafe manual queue"
            path = []
            for hint, play in zip(frames[::2], frames[1::2], strict=True):
                assert hint["move"] == play["move"] and play["kind"] == "play"
                if hint["kind"] == "red":
                    path.append(hint["move"])
                for fen in hint["positions"]:
                    parent = chess.Board(fen)
                    replies = (list(parent.legal_moves) if hint["kind"] == "red"
                               else [parent.parse_uci(hint["trigger"])])
                    for reply in replies:
                        parent.push(reply)
                        assert parent.fen() in play["positions"]
                        assert parent.is_legal(chess.Move.from_uci(play["move"]))
                        parent.pop()
            if i in (0,1,4):
                assert len(path) >= 3, (i, path)
            edges += verify(board, path)
            counts[len(path) if path else "white" if frames else "empty"] += 1
    print(len(items), "positions", edges, "reply edges", counts)


if __name__ == "__main__":
    main()
