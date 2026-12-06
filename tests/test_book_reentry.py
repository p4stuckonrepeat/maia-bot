"""Offline regression for historical book re-entry; run from repo root with python -m tests.test_book_reentry or python -m unittest discover -s tests -p test_book_reentry.py."""
import unittest
import chess
from bot.book import Book, key

class BookReentryTests(unittest.TestCase):
    def test_return_to_recorded_position(self):
        book = Book("/nonexistent")
        recorded = chess.Board()
        recorded.push_san("e4")
        recorded.push_san("e5")
        book.openings = {"player_white": {"color": "white", "positions": {key(recorded): [["g1f3", 1]]}}}
        cfg = {"openings": {"book": {"enabled": True, "reenter": True}}}
        self.assertEqual(book.pick("game", chess.Board(), chess.WHITE, cfg), (None, None))
        self.assertEqual(book.pick("game", recorded, chess.WHITE, cfg)[0].uci(), "g1f3")
        self.assertFalse(book.games["game"]["out"])
        self.assertEqual(book.pick("game", recorded, chess.BLACK, cfg), (None, None))

    def test_default_preserves_old_behavior(self):
        book = Book("/nonexistent")
        board = chess.Board()
        book.openings = {"player_white": {"color": "white", "positions": {key(board): [["e2e4", 1]]}}}
        cfg = {"openings": {"book": {"enabled": True}}}
        other = chess.Board()
        other.push_san("d4")
        other.push_san("d5")
        self.assertEqual(book.pick("game", other, chess.WHITE, cfg), (None, None))
        self.assertEqual(book.pick("game", board, chess.WHITE, cfg), (None, None))

if __name__ == "__main__":
    unittest.main()
