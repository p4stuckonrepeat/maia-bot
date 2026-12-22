"""Band schedule and integration regressions."""

import unittest
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock

import chess
import yaml

from bot.blunder import BlunderConfig, maybe_blunder
from bot.book import Book
from bot.main import Bot, Decision
from bot.style_memory import StyleConfig
from tools.verify_distribution import Gates


class ScheduleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.board = chess.Board()
        self.best = chess.Move.from_uci("e2e4")
        self.other = chess.Move.from_uci("d2d4")
        self.cfg = BlunderConfig(2000)
        self.rng = Mock()
        self.rng.random.return_value = 0.0

    def test_formula_and_gate(self) -> None:
        for elo, expected in ((1500, 0.10), (2000, 0.07), (2200, 0.058), (3000, 0.03)):
            self.assertAlmostEqual(BlunderConfig(elo).rate, expected)
        gate = Gates()
        for observed, expected in (
            (0, False),
            (0.054, False),
            (0.055, True),
            (0.085, True),
            (0.086, False),
            (0.12, False),
        ):
            data = {
                "tail_ratio": 3,
                "log_qq": 0.98,
                "r": 0.45,
                "elapsed_r": 0.42,
                "forced_n": 1,
                "forced_mean": 0.5,
                "forced_elapsed_mean": 0.6,
                "blunder_rate": observed,
            }
            self.assertEqual(gate.check(data)["blunders"], expected)

    def test_relative_to_policy_and_window(self) -> None:
        for loss in (79, 80, 150, 300, 301):
            candidates = [
                {"move": self.other, "policy": 0.2, "eval_cp": 50 - loss},
                {"move": self.best, "policy": 0.7, "eval_cp": 50},
                {"move": chess.Move.from_uci("g1f3"), "policy": 0.1, "eval_cp": 400},
            ]
            selected = maybe_blunder(self.board, candidates, self.cfg, rng=self.rng)
            self.assertEqual(selected, self.other if 80 <= loss <= 300 else None)

    def test_no_evaluation_on_miss(self) -> None:
        self.rng.random.return_value = self.cfg.rate
        evaluate = Mock()
        self.assertIsNone(
            maybe_blunder(
                self.board,
                [{"move": m, "policy": 0.5} for m in (self.best, self.other)],
                self.cfg,
                rng=self.rng,
                evaluate=evaluate,
            )
        )
        evaluate.assert_not_called()

    def test_schedule_bypasses_every_correction(self) -> None:
        with open("config-tal.yml") as stream:
            cfg = yaml.safe_load(stream)
        cfg["maia"]["elo"] = 2000
        maia = Mock()
        raw = [
            {"move": self.best, "policy": 0.99, "eval_cp": 20, "complexity": 0.6},
            {"move": self.other, "policy": 0.01, "eval_cp": -240},
        ]
        maia.choose.return_value = (self.best, raw, 0)
        guard = Mock(lock=Lock())
        bot = Bot(SimpleNamespace(cfg=cfg), None, maia, guard, "audit", Book(""))
        bot.blunder_rng = self.rng
        for _ in range(2):
            trace = Decision()
            move, *_ = bot.pick_move("g", self.board, {}, True, 2000, trace=trace)
            self.assertEqual(move, self.other)
            self.assertTrue(trace.blunder_fired)
            self.assertEqual(trace.policy_loss_cp, 260)
            self.assertEqual(trace.record["chosen_move"], self.other.uci())
        self.rng.random.assert_called_once()
        maia.choose_styled.assert_not_called()
        self.assertEqual(guard.method_calls, [])

    def test_weight_anchors(self) -> None:
        for name in ("config", "config-tal", "config-hikaru"):
            with open(name + ".yml") as stream:
                cfg = yaml.safe_load(stream)
            settings = StyleConfig(**cfg["style_memory"])
            self.assertEqual(settings.weights_for(2000), (0.02, 0.15))
            self.assertEqual(settings.weights_for(1500), (0.05, 0.30))
            self.assertEqual(cfg["quality_filter"]["max_loss_cp"], 500)
            self.assertEqual(cfg["timing"]["jitter_sec"], 1.5)

    def test_full_policy_precedes_shortlist_and_guard(self) -> None:
        with open("config-hikaru.yml") as stream:
            cfg = yaml.safe_load(stream)
        board = self.board
        maia = Mock()
        rare = chess.Move.from_uci("b2b4")

        def root(position, settings, opponent, candidates):
            self.assertIs(position, board)
            top = {"move": self.best, "policy": 0.9, "complexity": 0.4}
            settings["raw_policy"].extend(
                [
                    top,
                    {"move": self.other, "policy": 0.09},
                    {"move": rare, "policy": 0.01},
                ]
            )
            return self.best, [top], 0

        maia.choose.side_effect = root
        guard = Mock()
        guard.candidate_cp.side_effect = [0, -110, -160]
        bot = Bot(SimpleNamespace(cfg=cfg), None, maia, guard, "audit", Book(""))
        bot.blunder_rng = self.rng
        trace = Decision()
        choice, *_ = bot.pick_move("full", board, {}, True, 2000, trace=trace)
        self.assertEqual(choice, rare)
        self.assertEqual(trace.policy_loss_cp, 160)
        maia.choose.assert_called_once()
        maia.choose_styled.assert_not_called()

    def test_guard_threshold_and_direct_move_sign(self) -> None:
        from bot.engine import Guard
        from bot.quality import QualityConfig, QualityState

        guard = Mock(lock=Lock())
        guard.sf.analyse.return_value = {
            "score": chess.engine.PovScore(chess.engine.Cp(76), chess.BLACK)
        }
        self.assertEqual(Guard.candidate_cp(guard, self.board, self.best, 5000), -76)
        self.assertEqual(self.board.fen(), chess.STARTING_FEN)
        guard.score.return_value = 0
        with open("config.yml") as stream:
            cfg = QualityConfig(**yaml.safe_load(stream)["quality_filter"])
        for loss in (251, 500, 501):
            guard.after.side_effect = [-loss, 0]
            picked, _ = QualityState().apply(
                guard,
                self.board,
                self.other,
                [{"move": self.best, "policy": 0.16}],
                cfg,
            )
            self.assertEqual(picked, self.best if loss > 500 else self.other)
