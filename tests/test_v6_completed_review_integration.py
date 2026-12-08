"""Integration tests for completed historical PGN review (not live analysis)."""
import io
import os
import unittest
from unittest.mock import patch
import chess
import chess.pgn
from fastapi import HTTPException
from fastapi.testclient import TestClient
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


class HTTPContractTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(api.app)

    def test_v4_legacy_paths_and_review_alias_are_registered(self):
        routes = self.client.get("/openapi.json").json()["paths"]
        for path, methods in {
            "/": ("get",), "/health": ("get",),
            "/healthz": ("get",), "/readyz": ("get",),
            "/practice/new": ("post",), "/practice/move": ("post",),
            "/session": ("post",), "/session/{session_id}": ("get",),
            "/session/{session_id}/move": ("post",), "/study": ("post",),
            "/analyze": ("get", "post"), "/review": ("post",),
        }.items():
            for method in methods:
                self.assertIn(method, routes[path], (path, method))

    def test_health_aliases(self):
        self.assertTrue(self.client.get("/health").json()["ok"])
        self.assertEqual(self.client.get("/healthz").json()["status"], "ok")
        self.assertEqual(self.client.get("/readyz").json()["status"], "ready")

    def test_review_alias_matches_original_and_checks_auth(self):
        body = {"pgn": "1. f3 e5 2. g4 Qh4# 0-1", "max_positions": 4}
        with patch.object(api, "API_KEY", "test-key"), patch.object(
            api, "predict_one", return_value={"uci": "f2f3", "source": "TEST"}
        ) as predict:
            self.assertEqual(self.client.post("/review", json=body).status_code, 401)
            a = self.client.post("/review", json=body, headers={"X-API-Key": "test-key"})
            b = self.client.post("/analyze", json=body, headers={"Authorization": "Bearer test-key"})
            self.assertEqual(a.status_code, 200, a.text)
            self.assertEqual(b.status_code, 200, b.text)
            self.assertEqual(a.json(), b.json())
            self.assertEqual(a.json()["positions_reviewed"], 4)
            self.assertEqual(a.json()["review_policy"], "deterministic_completed_game")
            self.assertEqual(predict.call_count, 8)

    def test_review_rejects_unfinished_and_conflicting_results(self):
        invalid = [
            "1. e4 e5 *",
            '[Result "1-0"]\n\n1. e4 e5 0-1',
            '[Result "1-0"]\n\n1. e4 e5 *',
        ]
        with patch.object(api, "API_KEY", ""), patch.object(api, "predict_one") as predict:
            for pgn in invalid:
                for path in ("/review", "/analyze"):
                    response = self.client.post(path, json={"pgn": pgn})
                    self.assertEqual(response.status_code, 400, response.text)
            predict.assert_not_called()

    def test_review_browser_preflight(self):
        response = self.client.options("/review", headers={
            "Origin": "https://example.com",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn("POST", response.headers["access-control-allow-methods"])


if __name__ == "__main__":
    unittest.main()
