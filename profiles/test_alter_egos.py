"""Contract checks for the two Gaby presets."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import chess
from fastapi import HTTPException

from .players import Players, book_key, repertoire


class AlterEgos(unittest.TestCase):
    def test_book_entries_are_legal(self):
        data = json.loads(Path(__file__).with_name("alter_egos.json").read_text())
        for player, year, rating, rows in (("tal", 1958, 2695, 829), ("hikaru", 2015, 2799, 2183)):
            profile = data[player]
            self.assertEqual((profile["year"], profile["rating"], len(profile["book"])), (year, rating, rows))
            for key, (games, choices) in profile["book"].items():
                board = chess.Board(key + " 0 1")
                self.assertTrue(board.is_valid())
                self.assertGreaterEqual(games, 2)
                for uci, weight in choices.items():
                    self.assertGreater(weight, 0)
                    self.assertTrue(board.is_legal(chess.Move.from_uci(uci)))

    def test_stays_out_of_book_on_transposition(self):
        board = chess.Board()
        board.push_san("e4")
        board.push_san("e5")
        profile = {"book": {book_key(board): [2, {"g1f3": 1.}]}}
        self.assertIsNone(repertoire(profile, board))
        self.assertIsNotNone(repertoire(profile, board.copy(stack=False)))

    @patch.dict(os.environ, {"TOBY_DIR": "fixture"})
    def test_both_ratings_time_controls_and_no_fallback(self):
        with patch("profiles.toby.Toby") as worker, ExitStack() as stack:
            players = Players(stack)
            predict = worker.return_value.predict
            for profile, rating, base, mode in (("tal", 2695, 600, "rapid"), ("hiraku", 2799, 60, "bullet")):
                board = chess.Board()
                _, info = players.pick(profile, board)
                self.assertFalse(info["toby_used"])
                predict.assert_not_called()
                board.push_san("e4")
                board.push_san("f6")
                moves = list(board.legal_moves)
                predict.return_value = [0.] * (len(moves)-1) + [1.]
                move, info = players.pick(profile, board, clock=5, opponent_clock=10)
                self.assertEqual(move, moves[-1])
                self.assertTrue(info["toby_used"])
                self.assertEqual(predict.call_args.args[2:], (base, 5, 10))
                self.assertEqual(predict.call_args.kwargs["rating"], rating)
                self.assertEqual(predict.call_args.kwargs["control"], mode)
                predict.return_value = None
                with self.assertRaises(HTTPException) as failure:
                    players.pick(profile, board)
                self.assertEqual(failure.exception.status_code, 503)
                predict.reset_mock()

    @unittest.skipUnless(os.getenv("TOBY_DIR"), "Requires installed Toby 2.1")
    def test_real_handoff(self):
        with ExitStack() as stack:
            players = Players(stack)
            for profile in ("tal", "hiraku"):
                board = chess.Board()
                board.push_san("e4")
                _, info = players.pick(profile, board)
                self.assertTrue(info["known"])
                board.push_san("f6")
                move, info = players.pick(profile, board)
                self.assertTrue(board.is_legal(move))
                self.assertTrue(info["toby_used"])
