import unittest

import chess

from bot.book import key
from tal.v10_book import historical_choice
from tal.v11_policy import bullet_emergency_prior
from tal.v15_bullet import bullet_followups
from tal.v11_tactics import Budget, mate_two_after
from tal.v15_style import MODE_STYLE, coordinated_threat, initiative_policy


class InitiativeTests(unittest.TestCase):
    def test_all_modes_prefer_development_when_policy_is_nearly_tied(self):
        board = chess.Board()
        p = {"a2a3": .501, "b1c3": .499, "g1f3": 0.}
        for mode in MODE_STYLE:
            with self.subTest(mode=mode):
                q = initiative_policy(board, p, mode, {"a2a3": .5, "b1c3": .5})
                self.assertGreater(q["b1c3"], q["a2a3"])
                self.assertAlmostEqual(sum(q.values()), 1.)
                self.assertEqual(q["g1f3"], 0.)
        self.assertEqual(board.fen(), chess.STARTING_FEN)

    def test_long_modes_keep_clear_or_unsearched_alternatives_out(self):
        board = chess.Board()
        p = {"a2a3": .501, "b1c3": .499}
        for mode in ("rapid", "classical"):
            self.assertEqual(initiative_policy(board, p, mode, {"a2a3": .5}), p)
            self.assertEqual(initiative_policy(board, p, mode, {"a2a3": .6, "b1c3": .5}), p)

    def test_coordination_recognizes_new_shared_target(self):
        board = chess.Board("4k3/8/8/3q4/8/8/2N5/3RK3 w - - 0 18")
        self.assertEqual(coordinated_threat(board, board.parse_uci("c2b4")), 1.)
        self.assertEqual(coordinated_threat(board, board.parse_uci("c2a3")), 0.)

    def test_bullet_emergency_prefers_winning_material(self):
        board = chess.Board("4k3/8/8/3q4/3R4/8/8/4K3 w - - 0 1")
        prior = bullet_emergency_prior(board)
        self.assertEqual(set(prior), {m.uci() for m in board.legal_moves})
        self.assertEqual(max(prior, key=prior.get), "d4d5")

    def test_bullet_sparse_book_returns_to_policy(self):
        board = chess.Board()
        data = {"white": {key(board): {"h2h4": 2}}}
        self.assertEqual(historical_choice(data, board, mode="blitz"), "h2h4")
        self.assertIsNone(historical_choice(data, board, mode="bullet"))

    def test_bullet_guides_cover_proved_defenses_with_exact_positions(self):
        board = chess.Board("k7/8/2K5/8/8/8/8/5Q2 w - - 0 1")
        own = board.parse_uci("f1a6")
        after = board.copy()
        after.push(own)
        proof = mate_two_after(after, Budget(1000, 1.))
        self.assertTrue(proof)
        guides = bullet_followups(board, own, {"tactical_proofs": {"proven_mates": {own.uci(): proof}}})
        self.assertEqual({line["opponent"] for line in guides}, {m.uci() for m in after.legal_moves})
        for line in guides:
            future = after.copy()
            future.push_uci(line["opponent"])
            self.assertEqual(line["fen"], future.fen())
            future.push_uci(line["reply"])
            self.assertTrue(future.is_checkmate())

    def test_bullet_does_not_guess_at_opening_defenses(self):
        board = chess.Board()
        self.assertEqual(bullet_followups(board, board.parse_uci("e2e4"), {}), [])
