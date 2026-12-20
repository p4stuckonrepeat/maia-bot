import math
import unittest

import chess

from .dsc_personality import adapt_opening


class DSCPersonality(unittest.TestCase):
    def test_exact_book_is_not_shared_between_profiles(self):
        board = chess.Board()
        logits = {m.uci(): -math.log(20) for m in board.legal_moves}
        tal, te = adapt_opening(board, "tal", logits)
        hikaru, he = adapt_opening(board, "hiraku", logits)
        self.assertNotEqual(tal, hikaru)
        self.assertGreater(hikaru["b2b3"], tal["b2b3"])
        for d, e in ((tal, te), (hikaru, he)):
            self.assertAlmostEqual(sum(math.exp(p) for p in d.values()), 1)
            self.assertEqual(d.keys(), logits.keys())
            self.assertLessEqual(e.weight, .5)

    def test_no_low_likelihood_additions_or_off_book_persona_claim(self):
        board = chess.Board()
        logits = {m.uci(): -4. for m in board.legal_moves}
        logits["e2e4"] = -20.
        books = {"tal": {"white": {board.fen().rsplit(" ", 2)[0]: {"e2e4": 500, "e2e5": 1000}}}}
        same, evidence = adapt_opening(board, "tal", logits, books=books)
        self.assertIs(same, logits)
        self.assertEqual(evidence.source, "dsc-base")
        board.fullmove_number = 20
        same, evidence = adapt_opening(board, "hiraku", logits, books={})
        self.assertIs(same, logits)
        self.assertEqual(evidence.source, "dsc-base")
