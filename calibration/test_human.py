import io
import json
import unittest
from pathlib import Path

import chess

from calibration.human import TIERS, phase, sample, tier_for
from calibration.metrics import bands, summarize


class Reference(unittest.TestCase):
    def test_filter(self):
        for tier in TIERS:
            h = dict(Event="Rated Blitz game", WhiteElo=str(tier-50),
                     BlackElo=str(tier+50), Termination="Normal")
            self.assertEqual(tier_for(h), tier)
            for change in (dict(WhiteTitle="BOT"), dict(BlackTitle="BOT"),
                           dict(BlackElo=str(tier+51)), dict(WhiteElo="?"),
                           dict(Event="Casual Blitz game"), dict(Termination="Time forfeit")):
                self.assertIsNone(tier_for(h | change))

    def test_sample(self):
        header = """[Event "Rated Bullet game"]
[Site "test"]
[WhiteElo "1800"]
[BlackElo "1800"]
[TimeControl "60+0"]
[Termination "Normal"]

"""
        moves = " ".join(f"{n}. {a} {{ [%clk 0:00:29] }} {b} {{ [%clk 0:00:30] }}"
                         for n, (a, b) in enumerate([("Nf3", "Nf6"), ("Ng1", "Ng8")]*10, 1))
        pgn = header + moves + " 1-0\n\n"
        self.assertEqual(sample(io.StringIO(pgn.split("20.")[0]+"20. Ng1 1-0\n"))[1800], [])
        games = sample(io.StringIO(pgn*2))[1800]
        self.assertEqual(len(games), 1)
        self.assertEqual([x[1] for x in games[0]["moves"][:4]], [60, 60, 29, 30])
        games[0]["loss_cp"] = [30, 31, 149, 150] + [0]*36
        stats = summarize(games)
        self.assertEqual(stats["blunders"], 1)
        self.assertEqual(stats["accuracy"]["opening"]["plies"], 10)
        self.assertEqual(stats["accuracy"]["under30"]["plies"], 19)
        self.assertEqual(stats["accuracy"]["overall"]["rate"], 37/40)
        self.assertEqual(phase(chess.Board("7k/8/8/8/4P3/8/8/K7 w - - 0 6")), "endgame")

    def test_bands(self):
        human = dict(games=100, acpl=20, variance=100, blunders=2, accuracy={})
        bot = dict(human, games=200, acpl=23, variance=130, blunders=2.5)
        self.assertTrue(all(bands(human, bot).values()))
        self.assertFalse(any(bands(human, dict(bot, acpl=24, variance=131, blunders=3)).values()))
        self.assertIsNone(bands(human, dict(bot, games=199)))

    def test_cache(self):
        root = Path(__file__).parent
        groups = json.loads((root / "human-games.json").read_text())
        stats = json.loads((root / "human-stats.json").read_text())
        self.assertEqual(list(map(int, groups)), list(TIERS))
        seen = set()
        for tier, games in groups.items():
            for game in games:
                self.assertNotIn(game["site"], seen)
                seen.add(game["site"])
                self.assertGreaterEqual(len(game["moves"]), 40)
                self.assertTrue(all(abs(int(tier)-r) <= 50 for r in game["ratings"]))
            self.assertEqual(stats[tier], summarize(games))
