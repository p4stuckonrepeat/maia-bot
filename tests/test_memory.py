"""Line, repertoire, repeated-position and audit regression checks."""

import hashlib
import random
import unittest

import chess
import yaml

from bot.book import Book
from bot.memory import LineMemory, MemoryConfig, material_cp, position_hash
from bot.style_memory import StyleMemory
from tools.verify_distribution import memory_checks, stability


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.board = chess.Board()
        self.style = StyleMemory()
        self.move = chess.Move.from_uci("e2e4")

    def test_hash_forgetting_and_counts(self):
        line = LineMemory(config=MemoryConfig(forget_probability=1))
        expected = hashlib.sha1(
            self.board.fen().rsplit(" ", 2)[0].encode()
        ).hexdigest()[:16]
        self.assertEqual(position_hash(self.board), expected)
        line.remember(self.board, self.move, 0, "structure")
        self.board.fullmove_number += 10
        self.board.halfmove_clock += 3
        self.assertIsNone(line.transposition(self.board))
        self.assertFalse(line.nodes)
        self.assertFalse(line.is_repetition(self.board))
        line.remember(self.board, self.move, 0, "structure")
        self.assertTrue(line.is_repetition(self.board))
        self.board.castling_rights = 0
        self.assertNotEqual(position_hash(self.board), expected)

    def test_plan_changes_after_four_and_reuses(self):
        line = LineMemory(config=MemoryConfig(forget_probability=0))
        for age in range(1, 5):
            turn = line.prepare(self.board, self.style)
            self.assertEqual(turn.commit(self.move)["plan_age"], age)
            self.assertEqual(turn.bump, 0.4 if age > 1 else 0)
        line.plan = "aggression"
        self.assertFalse(line.plan_continues(self.board, self.move))
        self.assertTrue(line.plan_continues(self.board, chess.Move.from_uci("g1f3")))
        other = self.board.copy()
        other.push(self.move)
        line.prepare(other, self.style)
        self.assertEqual(line.plan_age, 0)
        turn = line.prepare(self.board, self.style)
        self.assertTrue(turn.reused)
        self.assertEqual(line.plan, "structure")
        self.assertAlmostEqual(turn.adjustment(self.move), 0.55)

    def test_draw_threshold_history_and_fen_only(self):
        for uci in ("g1f3", "g8f6", "f3g1", "f6g8", "g1f3", "g8f6", "f3g1"):
            self.board.push_uci(uci)
        draw = chess.Move.from_uci("f6g8")
        for history in (True, False):
            board = self.board if history else chess.Board(self.board.fen())
            line = LineMemory()
            if not history:
                for _ in range(2):
                    line.remember(board, draw, 0, "neutral")
            turn = line.prepare(board, self.style, -200)
            self.assertTrue(turn.threefold(draw))
            losing = turn.adjustment(draw)
            turn.eval_cp = -199
            self.assertAlmostEqual(losing - turn.adjustment(draw), 0.3)
        self.assertEqual(material_cp(self.board), 0)

    def test_mood_and_config(self):
        style = StyleMemory(0.99, 0.01, 0.5)
        for _ in range(8):
            style.apply_game_result("win")
        style.apply_game_result("draw")
        self.assertEqual(style.mood_delta, 0.1)
        self.assertEqual(style.current_style()["aggression"], 1.0)
        for _ in range(15):
            style.apply_game_result("loss")
        self.assertEqual(style.mood_delta, -0.1)
        self.assertEqual(style.current_style()["structure"], 0.0)
        with open("config.yml") as source:
            cfg = yaml.safe_load(source)
        fresh = StyleMemory.start(cfg, Book().openings, random.Random(1))
        self.assertEqual(fresh.mood_delta, 0)
        for color in chess.COLORS:
            self.assertEqual(len(fresh.choices(color)), 2)

    def test_maia_retry_and_session_result(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        from bot.main import Bot, Decision

        with open("config-tal.yml") as source:
            cfg = yaml.safe_load(source)
        maia = Mock()
        maia.choose_styled.return_value = (
            self.move,
            [{"move": self.move, "policy": 1.0}],
            0.0,
        )
        bot = Bot(SimpleNamespace(cfg=cfg), None, maia, None, "test", Book(""))
        for _ in range(2):
            trace = Decision()
            bot.pick_move("game", self.board, {}, chess.WHITE, 1800, trace=trace)
            self.assertEqual(trace.record["plan_age"], 1)
        maia.choose_styled.assert_called_once()
        bot.finish(
            "game", {"status": "mate", "winner": "white"}, chess.WHITE, "opp", 1800
        )
        self.assertEqual(bot.style_memory.mood_delta, 0.02)

    def test_gate_failures(self):
        rows = [
            {
                "game": 1,
                "profile": "tal",
                "fen": self.board.fen(),
                "plan_tag": str(i % 2),
            }
            for i in range(20)
        ]
        data = {
            "median": 6,
            "accuracy": 0.8,
            "eval_curve_variance": 2000,
            "plan_coherence": stability(rows, False),
        }
        probes = {
            "tal": {
                "reuse": 1.0,
                "forget": 0.0,
                "accepts_when_losing": False,
                "accepts_when_winning": True,
                "openings": {"white": {"after": 3, "configured": 2}},
            }
        }
        checks = memory_checks(data, data, probes, 2000)
        for key in (
            "plan_coherence",
            "tal_reuse",
            "tal_forget",
            "tal_draw",
            "tal_openings",
        ):
            self.assertFalse(checks[key])
