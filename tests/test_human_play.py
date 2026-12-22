"""Offline behavior checks with no downloaded models, waits, or server calls."""

import random
import unittest
from statistics import correlation, mean, median
from threading import Event, Lock
from types import SimpleNamespace
from unittest.mock import Mock

import chess

from bot.book import Book
from bot.main import Bot, Decision
from bot.quality import QualityConfig, QualityState
from bot.session import Session, SessionConfig
from bot.timing import TimingConfig, is_forced, sample_think_time, wait_for_move


class TimingTests(unittest.TestCase):
    def test_entropy_and_tail(self):
        rng = random.Random(21)
        cfg = TimingConfig()
        entropy = [rng.random() for _ in range(2000)]
        times = [sample_think_time(cfg, 2000, c, rng=rng) for c in entropy]
        self.assertGreater(correlation(entropy, times), 0.25)
        self.assertGreater(mean(times), median(times))
        self.assertEqual(len(set(times)), len(times))
        self.assertEqual(
            [cfg.median(x) for x in (1000, 1500, 1750, 2000, 2200, 2600)],
            [4.5, 4.5, 5.5, 6.5, 8.5, 8.5],
        )

    def test_pressure_and_cancellation(self):
        cfg = TimingConfig()

        def sample(clock):
            rng = random.Random(8)
            return [
                sample_think_time(cfg, 2000, 0.45, clock_ms=clock, initial_ms=300000, rng=rng)
                for _ in range(200)
            ]

        self.assertLess(median(sample(20000)), median(sample(200000)))
        self.assertEqual(max(sample(100)), 0)
        self.assertEqual(cfg.pressure(60000, 300000), 1)
        self.assertEqual(sample_think_time(TimingConfig(enabled=False), 2000, 0.5), 0)
        cancel = Event()
        cancel.set()
        self.assertFalse(wait_for_move(30, cancel, 0.1))
        self.assertTrue(wait_for_move(-1, Event(), 0.1))

    def test_recapture_and_forced_response(self):
        cfg = TimingConfig()
        b = chess.Board()
        b.push_san("e4")
        b.push_san("d5")
        self.assertFalse(is_forced(b, b.parse_san("exd5"), 0.4, cfg))
        b.push_san("exd5")
        self.assertTrue(is_forced(b, b.parse_san("Qxd5"), 0.4, cfg))
        self.assertTrue(is_forced(b, b.parse_san("Nf6"), 0.95, cfg))
        b = chess.Board("7k/8/5K2/8/8/8/8/7R b - - 0 1")
        self.assertEqual(b.legal_moves.count(), 1)
        self.assertTrue(is_forced(b, next(iter(b.legal_moves)), 0.4, cfg))
        for seed in range(100):
            self.assertLess(
                sample_think_time(cfg, 2200, 1, forced=True, rng=random.Random(seed)), 1
            )


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.board = chess.Board()
        self.move = chess.Move.from_uci("e2e4")
        self.other = chess.Move.from_uci("d2d4")
        self.guard = Mock(lock=Lock())
        self.gate = QualityState()

    def apply(self, loss=251, prob=0.15, evaluation=-300):
        self.guard.score.return_value = evaluation
        self.guard.after.side_effect = [-loss, 0]
        return self.gate.apply(
            self.guard,
            self.board,
            self.move,
            [{"move": self.other, "policy": prob}],
            QualityConfig(),
        )[0]

    def test_policy_eval_and_loss_boundaries(self):
        self.assertEqual(self.apply(prob=0.149), self.move)
        self.guard.score.assert_not_called()
        self.assertEqual(self.apply(evaluation=-301), self.move)
        self.guard.after.assert_not_called()
        for loss in (100, 150, 249, 250):
            self.assertEqual(self.apply(loss=loss), self.move)
        self.assertEqual(self.apply(), self.other)

    def test_cooldown(self):
        self.assertEqual(self.apply(), self.other)
        for turn in range(2, 7):
            self.board.fullmove_number = turn
            self.assertEqual(self.apply(), self.move)
        self.board.fullmove_number = 7
        self.assertEqual(self.apply(), self.other)


class SessionTests(unittest.TestCase):
    def test_pause_limits_fatigue(self):
        rng = random.Random(42)
        samples = [Session.draw(SessionConfig(), rng) for _ in range(5000)]
        for i, p in enumerate((0.8, 0.15, 0.05)):
            self.assertAlmostEqual(mean(s.category == i for s in samples), p, delta=0.025)
        self.assertTrue(all(5 <= s.limit <= 15 for s in samples))
        s = samples[0]
        initial = s.elo_offset
        for _ in range(s.limit - 1):
            s.finish(100, rng)
            self.assertTrue(105 <= s.resume_at <= 140)
            self.assertFalse(s.available(104))
            self.assertTrue(s.available(141))
        self.assertIn(initial - s.elo_offset, range(10, 16))
        self.assertFalse(s.available(141, reserved=1))
        s.finish(141, rng)
        self.assertFalse(s.available(200))

    def test_effective_elo(self):
        cfg = {"maia": {"elo": 2000}, "session": {}, "quality_filter": {}, "timing": {}}
        maia = Mock()
        maia.choose.return_value = (
            chess.Move.from_uci("e2e4"),
            [{"policy": 0.5, "complexity": 0.61}],
            0.0,
        )
        bot = Bot(SimpleNamespace(cfg=cfg), None, maia, None, "unit", Book(path=""))
        bot.session = Session(SessionConfig(), 6, 1, 10, completed=5)
        for clock, expected in ((300000, 1950), (15000, 1915)):
            trace = Decision()
            bot.pick_move(
                "g", chess.Board(), {"wtime": clock}, True, 1950, initial_ms=300000, trace=trace
            )
            self.assertEqual(maia.choose.call_args.args[1]["elo"], expected)
            self.assertEqual(trace.complexity, 0.61)
            self.assertEqual(cfg["maia"]["elo"], 2000)


class DistributionTests(unittest.TestCase):
    def test_gate_rejects_bad_metrics(self):
        from tools.verify_distribution import Gates

        valid = {
            "tail_ratio": 3,
            "log_qq": 0.98,
            "r": 0.4,
            "elapsed_r": 0.3,
            "forced_n": 1,
            "forced_mean": 0.5,
            "forced_elapsed_mean": 0.8,
            "blunder_rate": 0.06,
        }
        self.assertTrue(all(Gates().check(valid).values()))
        for key, value in (
            ("r", 0.25),
            ("elapsed_r", 0.2),
            ("tail_ratio", 1.5),
            ("log_qq", 0.9),
            ("forced_n", 0),
            ("forced_mean", 1.0),
            ("forced_elapsed_mean", 1.0),
            ("blunder_rate", 0.2),
            ("blunder_rate", 0),
        ):
            self.assertFalse(all(Gates().check(valid | {key: value}).values()), key)

    def test_admission_after_completion(self):
        cfg = {
            "session": {},
            "challenges": {
                "variants": ["standard"],
                "min_base_seconds": 180,
                "max_base_seconds": 900,
                "max_increment": 10,
                "accept_casual": True,
                "accept_humans": True,
                "max_games": 1,
            },
        }
        challenge = {
            "variant": {"key": "standard"},
            "timeControl": {"type": "clock", "limit": 300, "increment": 0},
        }
        bot = Bot(SimpleNamespace(cfg=cfg), Mock(), Mock(), None, "unit", Book(path=""))
        self.assertIsNone(bot.decline_reason(challenge))
        bot.session.resume_at = float("inf")
        self.assertEqual(bot.decline_reason(challenge), "later")
        bot.session.resume_at = 0
        bot.session.completed = bot.session.limit
        self.assertEqual(bot.decline_reason(challenge), "later")


if __name__ == "__main__":
    unittest.main()
