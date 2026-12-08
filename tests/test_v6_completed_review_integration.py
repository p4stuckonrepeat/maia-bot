"""Integration tests for completed historical PGN review (not live analysis)."""
import io
import os
import unittest
from unittest.mock import patch
import chess
import chess.pgn
from fastapi import HTTPException
from tal import v6_api as api


class CompletedReviewTests(unittest.TestCase):
    def test_equal_weight_ties_are_stable(self):
        board = chess.Board()
        top = [{"move": chess.Move.from_uci(u), "policy": .5} for u in ("e2e4", "d2d4")]
        with patch.object(api, "classical_score", return_value=0.), patch.object(api, "tal_plan_score", return_value=0.), patch.object(api.random, "random", side_effect=AssertionError("unexpected sampling")):
            for candidates in (top, top[::-1], top):
                move, _, _ = api.style_pick(board, candidates, completed_review=True)
                self.assertEqual(move.uci(), "d2d4")

    def test_unfinished_rejected(self):
        with self.assertRaises(HTTPException) as exc:
            api.analyze(api.CompletedGame(pgn="1. e4 e5 *"))
        self.assertEqual(exc.exception.status_code, 400)

    def test_terminal_result_mismatch_rejected(self):
        with self.assertRaises(HTTPException) as exc:
            api.analyze(api.CompletedGame(pgn='[Result "1-0"]\n\n1. f3 e5 2. g4 Qh4# 1-0'))
        self.assertEqual(exc.exception.status_code, 400)

    def test_completed_review_repeated_with_history(self):
        pgn = os.environ.get("TAL_REVIEW_FIXTURE")
        if not pgn:
            self.skipTest("historical fixture not supplied")
        with open(pgn) as f:
            games = []
            while g := chess.pgn.read_game(f):
                if not g.errors and g.headers.get("Result") in {"1-0","0-1","1/2-1/2"} and len(list(g.mainline_moves())) >= 48:
                    games.append(g)
                    if len(games) == 4:
                        break
        self.assertEqual(len(games), 4)
        for g in games:
            text = g.accept(chess.pgn.StringExporter(headers=True, variations=False, comments=False))
            req = api.CompletedGame(pgn=text, max_positions=8)
            original = api.predict_one
            seen = []
            def capture(board, *, completed_review=False):
                self.assertTrue(completed_review)
                result = original(board, completed_review=completed_review)
                seen.append((board.root().fen(), tuple(m.uci() for m in board.move_stack), result.get("uci")))
                return result
            with patch.object(api, "predict_one", side_effect=capture):
                a = api.analyze(req)
                first = seen[:]
                seen.clear()
                b = api.analyze(req)
                self.assertEqual(first, seen)
            self.assertEqual(a,b)
            self.assertEqual(a["review_policy"], "deterministic_completed_game")
            self.assertEqual(a["positions_reviewed"],8)
            self.assertEqual([len(x[1]) for x in first],[i * len(list(g.mainline_moves())) // 8 for i in range(8)])


if __name__ == "__main__":
    unittest.main()
