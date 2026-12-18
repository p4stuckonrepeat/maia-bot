"""Play a solo game against a local Tal or Hikaru Maia checkpoint."""
import argparse
import random

import chess

from .history import replay_position
from .practice import MODES, PracticeProfiles

LABELS = {"tal": "Tal", "hiraku": "Hikaru"}
SIDES = {"white": chess.WHITE, "black": chess.BLACK}
COMMANDS = "Enter SAN (Nf3, O-O) or UCI (g1f3). Commands: fen, moves, help, quit."


def parse_move(board, text):
    try:
        move = board.parse_uci(text.lower())
    except ValueError:
        move = board.parse_san(text)
    if not move or not board.is_legal(move):
        raise ValueError("Move is not legal")
    return move


def render_board(board, side):
    files = list(range(8) if side else range(7, -1, -1))
    ranks = range(7, -1, -1) if side else range(8)
    rows = []
    for rank in ranks:
        pieces = [board.piece_at(chess.square(file, rank)) for file in files]
        rows.append(f"{rank + 1}  " + " ".join(p.symbol() if p else "." for p in pieces))
    rows.append("   " + " ".join(chess.FILE_NAMES[file] for file in files))
    return "\n".join(rows)


def play(board, profile, side, runner, *, rng=None, mode="signature", read=input, write=print):
    """Keep the original Board and its move stack for the entire game."""
    if board.chess960 or board.uci_variant != "chess" or not board.is_valid():
        raise ValueError("Expected a valid standard chess position")
    opponent = LABELS[profile]
    write(f"{opponent} vs you. You're playing {'White' if side else 'Black'}.")
    write(COMMANDS)
    write(render_board(board, side))
    while True:
        outcome = board.outcome()
        if outcome is not None:
            reason = outcome.termination.name.lower().replace("_", " ")
            write(f"{outcome.result()} ({reason})")
            return outcome

        if board.turn == side:
            try:
                text = read("Your move> ").strip()
            except (EOFError, KeyboardInterrupt):
                write("Practice stopped.")
                return None
            command = text.lower()
            if command in {"quit", "exit"}:
                write("Practice stopped.")
                return None
            if command == "help":
                write(COMMANDS)
                continue
            if command == "fen":
                write(board.fen())
                continue
            if command == "moves":
                write(board.root().variation_san(board.move_stack) if board.move_stack else "No moves yet.")
                continue
            if not text:
                continue
            try:
                move = parse_move(board, text)
            except ValueError:
                write("Illegal or invalid move. Enter SAN or UCI (Nf3 or g1f3).")
                continue
        else:
            write(f"{opponent} thinking…")
            move = runner.pick(board, profile, rng=rng, mode=mode).choice.move
            if not move or not board.is_legal(move):
                raise RuntimeError(f"{opponent} returned an illegal move")
            write(f"{opponent} plays {board.san(move)} ({move.uci()}).")

        board.push(move)
        write(render_board(board, side))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=tuple(LABELS))
    parser.add_argument("--side", choices=tuple(SIDES), default="white")
    parser.add_argument("--fen", default=chess.STARTING_FEN)
    parser.add_argument("--move", action="append", default=[],
                        help="Play one initial UCI move from --fen before resuming; repeatable")
    parser.add_argument("--seed", type=int, help="Repeat the same sampling sequence")
    parser.add_argument("--mode", choices=MODES, default="signature")
    args = parser.parse_args()
    try:
        board = replay_position(args.fen, args.move)
        with PracticeProfiles() as runner:
            play(board, args.profile, SIDES[args.side], runner, rng=random.Random(args.seed), mode=args.mode)
    except KeyboardInterrupt:
        print("\nPractice stopped.")
    except (ValueError, RuntimeError, OSError, ImportError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
