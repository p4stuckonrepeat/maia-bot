import random
import unittest

import chess

from profiles.signature import MIN_RELATIVE_LOGP, choose_signature, contrast_needed, signature_roots


class PlayerSignature(unittest.TestCase):
    def setUp(self):
        self.board = chess.Board()
        self.own = {m.uci(): -10. for m in self.board.legal_moves}
        self.own.update(e2e4=-.8, d2d4=-1., g1f3=-2.2)
        self.peer = dict(self.own, e2e4=-.3, d2d4=-2.0, g1f3=-100.)
        self.roots = signature_roots(self.board, self.own, 6)

    def test_comparison_changes_a_close_tie_not_a_longshot(self):
        self.assertEqual(choose_signature(self.roots, self.own).move.uci(), "e2e4")
        self.assertEqual(choose_signature(self.roots, self.own, self.peer).move.uci(), "d2d4")
        self.assertTrue(contrast_needed(self.roots, self.own, False))
        self.own["d2d4"] = -2.0
        self.assertFalse(contrast_needed(self.roots, self.own, False))
        self.assertEqual(choose_signature(self.roots, self.own, self.peer).move.uci(), "e2e4")

    def test_seed_only_samples_own_plausible_moves(self):
        values = {choose_signature(self.roots, self.own, self.peer, rng=random.Random(i)).move.uci()
                  for i in range(50)}
        self.assertTrue(values <= {"e2e4", "d2d4", "g1f3"})
        self.assertGreater(len(values), 1)

    def test_skip_peer_when_only_favorite_is_eligible_even_with_seed(self):
        own = {m.uci(): -10. for m in self.board.legal_moves}
        own.update(e2e4=0., d2d4=MIN_RELATIVE_LOGP - .000001)
        roots = signature_roots(self.board, own, 6)
        self.assertFalse(contrast_needed(roots, own, True))
        a, b = random.Random(18), random.Random(18)
        self.assertEqual(choose_signature(roots, own, self.peer, rng=a),
                         choose_signature(roots, own, rng=b))
        self.assertEqual(a.getstate(), b.getstate())

        own["d2d4"] = MIN_RELATIVE_LOGP
        self.assertTrue(contrast_needed(roots, own, True))

    def test_raw_can_make_a_plausible_tactical_mistake(self):
        board = chess.Board()
        board.push_uci("f2f3")
        board.push_uci("e7e5")
        priors = {m.uci(): -10. for m in board.legal_moves}
        priors["g2g4"] = 0.
        native = choose_signature(signature_roots(board, priors, 6), priors)
        self.assertEqual(native.move.uci(), "g2g4")
        self.assertIsNone(native.cp)
