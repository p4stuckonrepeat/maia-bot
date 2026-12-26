"""Compare Bullet review probabilities on constructed middlegames at two clocks."""
import argparse
import importlib.util
from pathlib import Path
import sys
from unittest.mock import patch

import chess
import numpy as np

from src.bot import Bot, History
import bullet_search
from bullet_net import tactical_balance

POSITIONS = (
    "r2q1rk1/ppp2ppp/2npbn2/4p3/2B1P3/2NP1N2/PPP2PPP/R1BQ1RK1 w - - 0 12",
    "r1bq1rk1/pp3ppp/2nbpn2/2pp4/2PP4/2NBPN2/PP3PPP/R1BQ1RK1 w - - 0 10",
    "r1b2rk1/pp1nqppp/2pbpn2/3p4/3P4/2NBPN2/PPQ2PPP/R1B2RK1 w - - 0 12",
    "r1bq1rk1/pp2ppbp/2np1np1/2p5/2P1P3/2NP1N2/PP3PPP/R1BQKB1R w KQ - 0 10",
    "r1bq1rk1/ppp2ppp/2np1n2/2b1p3/2B1P3/2NP1N2/PPP2PPP/R1BQ1RK1 w - - 0 10",
    "r2q1rk1/pp2bppp/2n1pn2/3p4/3P4/2N1PN2/PP1QBPPP/R4RK1 w - - 0 14",
    "r1bqk2r/pp2bppp/2n1pn2/2pp4/2PP4/2N1PN2/PP2BPPP/R1BQ1RK1 b kq - 1 10",
    "r2q1rk1/pp3pbp/2n1bnp1/2pp4/2PP4/2N1PN2/PP3PPP/R1BQ1RK1 w - - 0 13",
    "r2q1rk1/pbpn1ppp/1p1bpn2/3p4/2PP4/1PN1PN2/PB1QBPPP/R4RK1 w - - 0 14",
    "r1bq1rk1/ppp2ppp/2np1n2/2b1p3/2B1P3/2PP1N2/PP3PPP/RNBQ1RK1 w - - 0 11",
    "r2q1rk1/pp1bbppp/2n1pn2/2pp4/3P4/2PBPN2/PP1N1PPP/R1BQR1K1 w - - 0 12",
    "r2q1rk1/pp3ppp/2n1bn2/2bp4/2P5/1PNBPN2/PB3PPP/R2Q1RK1 w - - 0 13",
    "r1bq1rk1/pp2ppbp/2np1np1/2p5/2P1P3/2NP1NP1/PP3PBP/R1BQ1RK1 w - - 0 12",
    "r1bq1rk1/pp3ppp/2n1pn2/2bp4/8/2NBPN2/PP3PPP/R1BQ1RK1 w - - 0 13",
    "r1bq1rk1/pp2ppbp/2np1np1/8/3NP3/2N1B3/PPP1BPPP/R2Q1RK1 w - - 0 13",
    "r2q1rk1/pbpn1ppp/1p1bpn2/3p4/2PP4/2NBPN2/PPQ2PPP/R1B2RK1 w - - 0 14",
    "r1bq1rk1/1p2bppp/p1n1pn2/3p4/3P4/2NB1N2/PPQ2PPP/R1B2RK1 w - - 0 12",
    "r4rk1/pp1nqppp/2p1bn2/3p4/3P4/2NBPN2/PPQ2PPP/2KR3R w - - 0 16",
)


def baseline(folder):
    """Use the older selector with the same networks and unchanged supporting code."""
    def load(name):
        spec = importlib.util.spec_from_file_location(name, folder / (name + ".py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    with patch.dict(sys.modules, {"bullet_plans": load("bullet_plans")}):
        return load("bullet_search")


def compare(bot, old, board, seconds):
    history = History(board)
    moves, instinct, raw = bot.bullet_net.policy(board, seconds / 60, include_raw=True)
    args = bot, history, moves, instinct, seconds, False, raw
    # Deep review allocates replies across candidates. Compare both distributions
    # on the very same scores, including the additional idea in the new shortlist.
    scores = {}
    evaluate = bullet_search.evaluate

    def record(bot, history, candidates, deep):
        values = evaluate(bot, history, candidates, deep)
        scores.update(zip(candidates, values))
        return values

    with patch.object(bot, "policy", return_value=bot.policy(history)):
        before = old.review(*args)
        with patch.object(bullet_search, "evaluate", record):
            after = bullet_search.review(*args)
    weights = np.array([before, after])[:, [moves.index(move) for move in scores]]
    np.testing.assert_allclose(weights.sum(axis=1), 1., atol=1e-6)
    assert np.all(weights >= 0)
    gap = max(scores.values()) - np.array(list(scores.values()))
    risk = np.array([tactical_balance(board, m) <= -2 for m in scores])
    return weights @ np.column_stack((gap, gap >= .04, gap >= .08, gap >= .12, risk))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline_src", type=Path, help="directory with v28 bullet_plans.py and bullet_search.py")
    old = baseline(parser.parse_args().baseline_src)
    bot = Bot("caruana", 1)
    results = []
    for fen in POSITIONS:
        for color in chess.COLORS:
            board = chess.Board(fen)
            board.turn = color
            assert board.is_valid()
            for seconds in (8, 30):
                results.append(compare(bot, old, board, seconds))
    print(len(results), "cases. Columns give mean gap, P(gap >= .04 / .08 / .12), P(balance <= -2)")
    for name, row in zip(("baseline", "current"), np.mean(results, axis=0)):
        print(name, row.round(5))


if __name__ == "__main__":
    main()
