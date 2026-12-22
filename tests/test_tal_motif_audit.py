"""Regression tests for offline historical motif labels."""
import unittest
import chess
from tal.motif_audit_v22 import labels

class MotifLabelsTest(unittest.TestCase):
    def classify(self, fen, moves):
        board = chess.Board(fen)
        line = []
        check = board.copy()
        for uci in moves:
            move = chess.Move.from_uci(uci)
            self.assertIn(move, check.legal_moves)
            check.push(move)
            line.append(move)
        result = labels(board, line)
        self.assertEqual(board.fen(), fen)
        return result

    def test_direct_piece_offer(self):
        result = self.classify("q6k/8/8/8/8/8/8/R5K1 w - - 0 1",
                               ["a1a7", "a8a7", "g1h2"])
        self.assertIn("direct_piece_offer_proxy", result)
        self.assertIn("persistent_material_loss", result)

    def test_unrelated_material_loss_not_direct_offer(self):
        result = self.classify("q6k/8/8/8/8/8/8/RN4K1 w - - 0 1",
                               ["b1c3", "a8a1", "g1h2"])
        self.assertIn("persistent_material_loss", result)
        self.assertNotIn("direct_piece_offer_proxy", result)

    def test_immediate_recapture_not_persistent_loss(self):
        result = self.classify("q6k/8/1B6/8/8/8/8/R5K1 w - - 0 1",
                               ["a1a7", "a8a7", "b6a7"])
        self.assertNotIn("persistent_material_loss", result)
        self.assertNotIn("direct_piece_offer_proxy", result)

if __name__ == "__main__":
    unittest.main()
