"""Offline Tal v4 study CLI. No HTTP listener or browser integration.

Usage (from the Tal v4 source tree):
  python local_study.py --fen "..." --assets /path/to/tal_assets
  python local_study.py --pgn game.pgn --assets /path/to/tal_assets
  python local_study.py --self-test
"""
import argparse
import io
import json
import os
from pathlib import Path
import sys

import chess
import chess.pgn

from server import FrozenPolicy


def load_pgn(text):
    stream = io.StringIO(text)
    game = chess.pgn.read_game(stream)
    if game is None or game.errors:
        raise ValueError("Invalid PGN")
    if chess.pgn.read_game(stream) is not None:
        raise ValueError("Supply exactly one PGN game")
    board = game.board()
    if not board.is_valid() or board.chess960 or type(board) is not chess.Board:
        raise ValueError("Only valid standard chess positions are supported")
    for move in game.mainline_moves():
        if move not in board.legal_moves:
            raise ValueError("Illegal PGN move")
        board.push(move)
    return board


def load_fen(fen):
    board = chess.Board(fen)
    if not board.is_valid():
        raise ValueError("Invalid standard chess position")
    return board


def analyze(board, policy):
    outcome = board.outcome(claim_draw=False)
    result = {
        "model": "chessds-dsc-150m-v1",
        "fen": board.fen(),
        "history": [move.uci() for move in board.move_stack],
        "turn": "white" if board.turn else "black",
        "predicted_move": None,
        "san": None,
        "result": outcome.result() if outcome else None,
    }
    if outcome is None:
        move = chess.Move.from_uci(policy(board))
        if move not in board.legal_moves:
            raise RuntimeError("Model returned an illegal move")
        result["predicted_move"] = move.uci()
        result["san"] = board.san(move)
    return result


def self_test():
    board = load_fen(chess.STARTING_FEN)
    assert analyze(board, lambda b: "e2e4")["predicted_move"] == "e2e4"
    board = load_pgn("1. e4 e5 2. Nf3 *")
    assert len(board.move_stack) == 3 and not board.turn
    assert analyze(board, lambda b: "b8c6")["san"] == "Nc6"
    board = load_pgn("1. f3 e5 2. g4 Qh4# 0-1")
    assert analyze(board, lambda b: None)["result"] == "0-1"
    assert analyze(board, lambda b: None)["predicted_move"] is None
    try:
        analyze(chess.Board(), lambda b: "e2e5")
    except RuntimeError:
        pass
    else:
        raise AssertionError("Illegal model move accepted")
    print("Local study parser and response self-tests passed (mock policy).")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--fen")
    source.add_argument("--pgn", type=Path)
    source.add_argument("--self-test", action="store_true")
    parser.add_argument("--assets", type=Path,
                        default=Path(os.environ.get("TAL_ASSETS", "./tal_assets")))
    parser.add_argument("--threads", type=int, choices=(1, 2, 3, 4), default=1)
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    try:
        board = load_fen(args.fen) if args.fen is not None else load_pgn(
            args.pgn.read_text(encoding="utf-8-sig"))
        policy = FrozenPolicy(args.assets, args.threads)
        print(json.dumps(analyze(board, policy), indent=2))
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"Study error: {exc}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
