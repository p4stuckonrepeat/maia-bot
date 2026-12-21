"""Aggregate paired UCI moves/pre-move clocks and successive-position losses."""
import json
import statistics
import sys
from pathlib import Path

import chess

from calibration.human import phase


def summarize(games):
    if not games:
        return {"games": 0}
    samples = {key: [] for key in ("overall", "opening", "middlegame", "endgame", "under30")}
    means = []
    for game in games:
        board = chess.Board()
        losses = game["loss_cp"]
        means.append(statistics.mean(losses))
        for (uci, clock), loss in zip(game["moves"], losses, strict=True):
            samples["overall"].append(loss)
            samples[phase(board)].append(loss)
            if clock is not None and clock < 30:
                samples["under30"].append(loss)
            board.push_uci(uci)
    return dict(games=len(games), acpl=statistics.mean(means),
                variance=statistics.variance(means) if len(means) > 1 else None,
                blunders=sum(x >= 150 for x in samples["overall"]) / len(games),
                accuracy={key: dict(plies=len(values),
                                    rate=sum(x <= 30 for x in values)/len(values) if values else None)
                          for key, values in samples.items()})


def bands(reference, engine):
    if reference["games"] < 100 or engine["games"] != 200:
        return None
    checks = {key: abs(reference[key]-engine[key]) <= tolerance
              for key, tolerance in (("acpl", .15*reference["acpl"]),
                                     ("variance", .30*reference["variance"]),
                                     ("blunders", .5))}
    for key, sample in reference["accuracy"].items():
        a, b = sample["rate"], engine["accuracy"][key]["rate"]
        checks[key] = None if None in (a, b) else abs(a-b) <= .05
    return checks


if __name__ == "__main__":
    groups = json.loads(Path(sys.argv[1]).read_text())
    scores = {}
    for path in sys.argv[2:]:
        scores.update(json.loads(line) for line in Path(path).read_text().splitlines())
    for games in groups.values():
        for game in games:
            game["loss_cp"] = scores[game["site"]]
    root = Path(__file__).parent
    with (root / "human-games.json").open("w") as out:
        out.write("{\n")
        for i, (tier, games) in enumerate(groups.items()):
            if i:
                out.write(",\n")
            out.write(json.dumps(tier) + ":[\n")
            out.write(",\n".join(json.dumps(g, separators=(",", ":")) for g in games))
            out.write("]")
        out.write("\n}\n")
    stats = {tier: summarize(games) for tier, games in groups.items()}
    (root / "human-stats.json").write_text(json.dumps(stats, indent=2) + "\n")
