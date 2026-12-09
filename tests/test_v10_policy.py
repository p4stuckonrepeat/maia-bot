import json
from pathlib import Path
import tempfile
import math
import random
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import chess
from research.v6_independent.test_long_horizon import Fake
from tal.v10_policy import (TalSearch, Tal10, PROFILES, history_key, leaf_value,
                           correction, rank_invariant_winner, immediate_choice)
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

    def test_forced_and_mate_moves_require_no_neural_predictions(self):
        class NoBook:
            def pick(self,*_):
                raise AssertionError('immediate decisions must not even consult the book')
        policy = Tal10(None, Neutral(), NoBook())
        forced = chess.Board('8/8/8/8/8/1k6/r7/K7 w - - 0 1')
        self.assertEqual(policy.select(forced),'a1b1')
        self.assertEqual(policy.last_source,'FORCED')
        self.assertEqual(policy.last_stats['evaluated_boards'],0)
        mate = chess.Board()
        for u in ('f2f3','e7e5','g2g4'):
            mate.push_uci(u)
        self.assertEqual(policy.select(mate),'d8h4')
        self.assertEqual(policy.last_source,'MATE_IN_ONE')
        self.assertEqual(policy.last_stats['evaluated_boards'],0)

    def test_rank_invariance_bound_including_outside_pool(self):
        rng = random.Random(101001)
        shortcuts = 0
        for _ in range(3000):
            xs = [rng.random()**6 for _ in range(rng.randint(2,30))]
            total = sum(xs)
            p = {str(i):x/total for i,x in enumerate(xs)}
            u = rank_invariant_winner(p)
            if u is None:
                continue
            shortcuts += 1
            others = [v for v in p if v != u]
            for pool in ([u,*others[:2]], [u,*others], [u]):
                scores = {v:0. if v == u else 1. for v in pool}
                q = correction(p,scores)
                self.assertEqual(max(q,key=q.get),u)
        self.assertGreater(shortcuts,100)
        # A naive 90% confidence shortcut is insufficient: this correction
        # can still change its winner in the worst supported continuation.
        self.assertIsNone(rank_invariant_winner({'a':.9,'b':.1}))
        self.assertGreater(correction({'a':.9,'b':.1},{'a':0.,'b':1.})['b'],.5)

    def test_correction_matches_previous_valid_score_behavior(self):
        from research.v6_independent.adaptive_research_v72 import correction as previous
        p={'a':.6,'b':.25,'c':.1,'d':.05}
        s={'a':.2,'b':.8,'c':.3}
        q=correction(p,s)
        for u,v in previous(p,s).items():
            self.assertAlmostEqual(q[u],v)
        with self.assertRaises(ValueError):
            correction(p,{'a':2.})


if __name__ == "__main__":
    unittest.main()
