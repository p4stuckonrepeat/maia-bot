"""Contract checks for the two Gaby presets."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import chess
from fastapi import HTTPException

from .players import Players, book_key, opening_weights, repertoire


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

    def test_opening_rotation_stays_in_book_and_keeps_singletons(self):
        data = json.loads(Path(__file__).with_name("alter_egos.json").read_text())
        for player in data.values():
            for key, (_, choices) in player["book"].items():
                board = chess.Board(key + " 0 1")
                moves = list(board.legal_moves)
                regular = {u for u, w in choices.items() if w >= .05 * max(choices.values())}
                for previous in [None, *choices]:
                    weights = opening_weights(board, moves, choices, previous)
                    allowed = {m.uci() for m,w in zip(moves, weights) if w}
                    self.assertTrue(allowed and allowed <= choices.keys())
                    lead = max(moves, key=lambda m: choices.get(m.uci(), 0.))
                    if board.is_check() or board.is_capture(lead):
                        self.assertEqual(weights, [choices.get(m.uci(), 0.) for m in moves])
                    else:
                        self.assertEqual(allowed, choices.keys())
        b = chess.Board()
        for u in 'e4 e5 Nf3 Nc6 Bc4 Bc5 d3 d6'.split():
            b.push_san(u)
        moves = [b.parse_san(m) for m in ['O-O', 'Nc3']]
        self.assertEqual(opening_weights(b, moves, {'e1g1':.6,'b1c3':.4}, 'e1g1'), [.6,.4])

    @patch.dict(os.environ, {"TOBY_DIR": "fixture"})
    def test_opening_memory_is_used_by_both_paths(self):
        with patch("profiles.toby.Toby") as worker, ExitStack() as stack:
            players = Players(stack)
            for profile in ('tal','hiraku'):
                for first in (None, 'e4', 'd4'):
                    board = chess.Board()
                    if first:
                        board.push_san(first)
                    last = None
                    for _ in range(10):
                        with patch("profiles.players.opening_weights", wraps=opening_weights) as rotation:
                            move, _ = players.pick(profile, board, previous=last)
                            self.assertEqual(rotation.call_args.args[-1], last)
                        last = move.uci()
            board = chess.Board()
            board.push_san('e4')
            # Tal has one recorded reply after the Sicilian. Hikaru has three.
            prior = {'c7c5':'g1f3'}
            with patch("profiles.players.opening_weights", wraps=opening_weights) as rotation:
                self.assertIsNotNone(players.plan_reply('hiraku', board, None, 60, None, prior))
                self.assertEqual(rotation.call_args.args[-1], 'g1f3')
            self.assertEqual(players.plan_reply('tal', board, None, 600, None, prior).reply, 'g1f3')
            worker.return_value.predict.assert_not_called()

    def test_repeat_discount_does_not_force_alternation(self):
        board = chess.Board()
        moves = [board.parse_uci(u) for u in ('e2e4', 'd2d4')]
        choices = {'e2e4': 90., 'd2d4': 10.}
        initial = opening_weights(board, moves, choices)
        repeat = opening_weights(board, moves, choices, 'e2e4')
        self.assertAlmostEqual(repeat[0], .8 * initial[0])
        self.assertAlmostEqual(repeat[1], initial[1])
        self.assertGreater(repeat[0], repeat[1])
        self.assertTrue(all(w > 0 for w in repeat))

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
