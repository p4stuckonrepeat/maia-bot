import random
import unittest

import chess

from profiles.maia_guard import choose_maia


def priors(board, **favorites):
    return {m.uci(): favorites.get(m.uci(), -12.) for m in board.legal_moves}


class MaiaGuard(unittest.TestCase):
    def test_takes_immediate_mate_outside_shortlist(self):
        board = chess.Board("7k/8/5KQ1/8/8/8/8/8 w - - 0 1")
        result = choose_maia(board, priors(board, g6h6=0.), shortlist_size=1)
        self.assertEqual(result.move.uci(), "g6g7")
        self.assertNotIn(result.move, result.shortlist)
        self.assertEqual(result.guard, "mate_in_one")
        self.assertIsNone(result.cp)

    def test_searches_outside_priors_to_avoid_immediate_mate(self):
        board = chess.Board("7k/8/5KQ1/8/8/8/p7/8 b - - 0 1")
        result = choose_maia(board, priors(board, a2a1n=0., a2a1q=-.1), shortlist_size=1)
        self.assertEqual(result.move.uci(), "a2a1q")
        self.assertEqual(result.guard, "avoided_mate_next")
        self.assertEqual(result.checked_roots, 2)

    def test_fools_mate_disallowed_even_with_sampling(self):
        board = chess.Board()
        for uci in ("f2f3", "e7e5"):
            board.push_uci(uci)
        before = board.fen(), list(board.move_stack)
        inputs = priors(board, g2g4=0., g2g3=-1., e2e4=-2.)
        for seed in range(10):
            result = choose_maia(board, inputs, shortlist_size=3, rng=random.Random(seed))
            self.assertNotEqual(result.move.uci(), "g2g4")
        self.assertEqual((board.fen(), board.move_stack), before)

    def test_soft_material_penalty_detects_a_hanging_queen(self):
        board = chess.Board("4k3/8/8/4p3/8/8/3Q4/4K3 w - - 0 1")
        inputs = priors(board, d2d4=0., d2c2=-.8)
        self.assertEqual(choose_maia(board, inputs, shortlist_size=2).move.uci(), "d2d4")
        self.assertEqual(choose_maia(board, inputs, shortlist_size=2, material_weight=.20).move.uci(), "d2c2")

    def test_unavoidable_mate_is_reported_as_such(self):
        board = chess.Board("k7/2K5/4Q3/8/8/8/8/8 b - - 0 1")
        result = choose_maia(board, priors(board))
        self.assertEqual(result.move.uci(), "a8a7")
        self.assertEqual(result.guard, "forced_mate_next")
        self.assertEqual(result.safe_count, 0)

    def test_bad_priors_fail_instead_of_switching_to_an_engine(self):
        board = chess.Board()
        with self.assertRaisesRegex(ValueError, "finite Maia priors"):
            choose_maia(board, {"e2e4": 0.})
