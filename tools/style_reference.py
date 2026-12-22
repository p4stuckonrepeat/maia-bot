"""Reproduce the 2000 proxy groups and descriptive master archive measurements.

Read cached Lichess games and optional local PGN Mentor ZIPs only.
Example: python -m tools.style_reference --stockfish /usr/games/stockfish
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import random
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from statistics import median

import chess
import chess.engine
import chess.pgn

from tools.style_audit import CLOCK_WINDOWS, FIRST, HOLDOUT, SIGNAL, SOUND_CP, features
from tools.verify_distribution import BLUNDER_CP, ROOT, score

ARCHIVE_SAMPLE = 400
SEED = 714
ARCHIVES = {
    "Tal": "4fef900575a39450bfe953fd60ede363c2d72994fdf388494374d68708588afd",
    "Nakamura": "e4b0df3abbdb0c733a37b368ae6567ba1130acfbf6b8cb600cec978790891055",
}


@dataclass
class Turn:
    board: chess.Board
    move: chess.Move
    seconds: float | None = None

    def loss(self, engine: chess.engine.SimpleEngine) -> int:
        """Use the same mover sign and bounded independent judge as the bot audit."""
        child = self.board.copy(stack=False)
        child.push(self.move)
        return max(0, score(engine, self.board) + score(engine, child))


def lichess() -> Iterator[list[Turn]]:
    """Cached clocks belong to the mover before each decision."""
    games = json.loads((ROOT / "calibration/human-games.json").read_text())["2000"]
    for game in games:
        moves = game["moves"]
        increment = int(game["tc"].split("+")[1])
        board = chess.Board()
        turns = []
        for i, (uci, clock) in enumerate(moves):
            seconds = (
                max(0.0, clock + increment - moves[i + 2][1])
                if i + 2 < len(moves)
                else None
            )
            move = board.parse_uci(uci)
            turns.append(Turn(board.copy(stack=False), move, seconds))
            board.push(move)
        yield turns


def archive(name: str, path: Path) -> Iterator[list[Turn]]:
    """Select fixed games from the exact published snapshot used for the audit."""
    if hashlib.sha256(path.read_bytes()).hexdigest() != ARCHIVES[name]:
        raise ValueError(f"{name} archive changed. Regenerate as a new study.")
    with zipfile.ZipFile(path) as source:
        texts = source.read(name + ".pgn").decode("latin1").split("[Event ")[1:]
    for text in random.Random(SEED).sample(texts, ARCHIVE_SAMPLE):
        game = chess.pgn.read_game(io.StringIO("[Event " + text))
        if not game or game.errors:
            raise ValueError("Invalid archive game")
        white = game.headers["White"].startswith(name + ",")
        black = game.headers["Black"].startswith(name + ",")
        if white == black:
            raise ValueError("Ambiguous player")
        board = game.board()
        turns = []
        for move in game.mainline_moves():
            if board.turn == white:
                turns.append(Turn(board.copy(stack=False), move))
            board.push(move)
        yield turns


def measure(
    games: Iterator[list[Turn]],
    engine: chess.engine.SimpleEngine,
    *,
    group: bool = False,
) -> dict:
    """Assign the proxy from moves 9–16 and score only later attempts."""
    counts = Counter()
    times = defaultdict(list)
    openings = Counter()
    offers = []
    groups = {profile: Counter() for profile in SIGNAL}
    controls = Counter()
    for turns in games:
        entered = False
        early = Counter()
        for turn in turns:
            board = turn.board
            side = board.turn
            number = board.fullmove_number
            if board.ply() == 0:
                openings[turn.move.uci()] += 1
            if number < FIRST:
                continue
            flags = features(board, turn.move)
            counts.update(flags)
            counts["moves"] += 1
            if not entered and board.occupied.bit_count() <= 12:
                times["entry"].append(number)
                entered = True
            for key in ("storm", "lift"):
                if flags[key]:
                    times[key + "_move"].append(number)
            if turn.seconds is not None:
                controls["clocked"] += 1
                controls["sub1"] += turn.seconds < 1
                for key, (a, b) in CLOCK_WINDOWS.items():
                    if a <= number <= b:
                        times[key].append(turn.seconds)
            if flags["offer"]:
                offers.append(turn.loss(engine))
            if not group:
                continue
            if number < HOLDOUT:
                early[side] += int(flags["capture"] or flags["check"]) - int(
                    flags["quiet_cover"]
                )
                continue
            profile = "tal" if early[side] >= 0 else "hikaru"
            bucket = groups[profile]
            bucket["decisions"] += 1
            if flags[SIGNAL[profile]]:
                loss = offers[-1] if flags["offer"] else turn.loss(engine)
                bucket["attempts"] += 1
                bucket["sound"] += loss <= SOUND_CP
                bucket["blunders"] += loss >= BLUNDER_CP
    return {
        "counts": counts,
        "medians": {k: median(v) for k, v in times.items()},
        "clock": controls,
        "white_first": openings,
        "offer_sound": sum(x <= SOUND_CP for x in offers),
        "offer_blunders": sum(x >= BLUNDER_CP for x in offers),
        "proxies": groups if group else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stockfish", default="/usr/games/stockfish")
    for name in ARCHIVES:
        parser.add_argument("--" + name.lower(), type=Path)
    args = parser.parse_args()
    engine = chess.engine.SimpleEngine.popen_uci(args.stockfish)
    try:
        results = {"2000": measure(lichess(), engine, group=True)}
        for name in ARCHIVES:
            path = getattr(args, name.lower())
            if path:
                results[name] = measure(archive(name, path), engine)
        print(json.dumps(results, indent=2))
    finally:
        engine.quit()


if __name__ == "__main__":
    main()
