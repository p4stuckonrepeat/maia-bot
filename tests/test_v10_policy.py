import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import chess
from research.v6_independent.test_long_horizon import Fake
from tal.v10_policy import TalSearch, Tal10, PROFILES, history_key, leaf_value
from tal.v10_style import FEATURES, HistoricalStyle, features


class Neutral:
    strength = 0
    def apply(self, board, p):
        return dict(p)


class Search(TalSearch):
    def __init__(self, mode="rapid"):
        super().__init__(None, Neutral(), mode)
        self.depths = []
    def predict(self, boards):
        return Fake.predict(self, boards)


class PolicyTests(unittest.TestCase):
    def test_modes_are_bounded_and_do_not_mutate_history(self):
        b = chess.Board()
        for u in ("e2e4", "c7c5", "g1f3", "d7d6"):
            b.push_uci(u)
        before = (b.fen(), list(b.move_stack))
        for mode, profile in PROFILES.items():
            policy = Search(mode)
            with patch("tal.v10_policy.triggers", return_value=["forcing"]):
                p = policy.weights(b)
            self.assertEqual(set(p), {m.uci() for m in b.legal_moves})
            self.assertAlmostEqual(sum(p.values()), 1)
            self.assertLessEqual(policy.last_boards, profile.max_boards)
            self.assertLessEqual(policy.last_depth, profile.max_depth)
            self.assertEqual((b.fen(), b.move_stack), before)

    def test_time_budget_keeps_completed_root_distribution(self):
        policy = Search("blitz")
        with patch("tal.v10_policy.time.monotonic", side_effect=[0, 3, 3]):
            p = policy.weights(chess.Board())
        self.assertEqual(policy.last_depth, 0)
        self.assertEqual(policy.last_stats["budget_stop"], "time")
        self.assertAlmostEqual(sum(p.values()), 1)

    def test_cache_distinguishes_causal_history_and_modes(self):
        from research.v6_independent.adaptive_research_v72 import DiverseBook
        book = DiverseBook()
        policy = Tal10(None, Neutral(), book)
        b = chess.Board()
        u = policy.select(b, "bullet")
        self.assertEqual(u, policy.select(b, "bullet"))
        self.assertTrue(policy.last_stats["cache_hit"])
        policy.select(b, "rapid")
        self.assertFalse(policy.last_stats["cache_hit"])
        for u in ("g1f3", "g8f6", "f3g1", "f6g8"):
            b.push_uci(u)
        other = chess.Board(b.fen())
        self.assertNotEqual(history_key(b), history_key(other))
        self.assertEqual(b.fen(), other.fen())

    def test_mate_is_preserved(self):
        b = chess.Board()
        for u in ("f2f3", "e7e5", "g2g4"):
            b.push_uci(u)
        p = Search("bullet").weights(b)
        self.assertEqual(max(p, key=p.get), "d8h4")
        self.assertEqual(p["d8h4"], 1)

    def test_feature_mirror_and_board_integrity(self):
        b = chess.Board()
        for u in ("e2e4", "e7e5", "g1f3", "b8c6"):
            b.push_uci(u)
        before = b.fen(), list(b.move_stack)
        row = features(b, chess.Move.from_uci("f1b5"))
        self.assertEqual(len(row), len(FEATURES))
        self.assertTrue(all(-1 <= v <= 1 for v in row))
        self.assertEqual((b.fen(), b.move_stack), before)
        # Mirror without history: history features must be absent on both.
        x = chess.Board(b.fen())
        mirrored = x.mirror()
        self.assertEqual(features(x, chess.Move.from_uci("f1b5")),
                         features(mirrored, chess.Move.from_uci("f8b4")))

    def test_style_artifact_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"style.json"
            data = {"features": list(FEATURES), "weights": [0]*len(FEATURES), "enabled": False, "strength": 0}
            path.write_text(json.dumps(data))
            self.assertEqual(HistoricalStyle(path).strength, 0)
            data["weights"][0] = float("nan")
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                HistoricalStyle(path)

    def test_optional_draw_is_not_an_automatic_terminal_node(self):
        board = chess.Board("7k/8/8/8/8/8/6RK/8 w - - 100 52")
        self.assertTrue(board.can_claim_draw())
        pred = SimpleNamespace(wdl=SimpleNamespace(win=.8, draw=.1, loss=.1))
        self.assertAlmostEqual(leaf_value(board, board.turn, pred), .85)


if __name__ == "__main__":
    unittest.main()
