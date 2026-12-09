"""HTTP regression tests: stateful opponent, position analyze, aggregate PGN review."""
import chess
import unittest
from fastapi.testclient import TestClient
from tal.v7_experimental_api import create_app


class Tests(unittest.TestCase):
    def setUp(self):
        self.key = "private-test-key-123456"
        self.calls = 0

        def policy(b):
            self.calls += 1
            policy.last_source = "DSC_ADAPTIVE_2PLY"
            return sorted(m.uci() for m in b.legal_moves)[0]

        self.client = TestClient(create_app(policy, self.key))
        self.h = {"X-API-Key": self.key}

    def start(self, side="white"):
        return self.client.post("/practice/new", headers=self.h, json={"side": side, "strength": "advanced"})

    def test_auth(self):
        self.assertEqual(self.client.post("/practice/new", json={}).status_code, 401)
        self.assertEqual(
            self.client.post(
                "/practice/new",
                headers={"Authorization": "Bearer " + self.key},
                json={},
            ).status_code,
            200,
        )

    def test_stateful_legal_play(self):
        s = self.start().json()
        self.assertEqual(s["moves"], [])
        gid = s["game_id"]
        bad = self.client.post("/practice/move", headers=self.h, json={"game_id": gid, "move": "e2e5"})
        self.assertEqual(bad.status_code, 400)
        r = self.client.post("/practice/move", headers=self.h, json={"game_id": gid, "move": "e2e4"})
        self.assertEqual(r.status_code, 200)
        data = r.json()
        b = chess.Board()
        for u in data["moves"]:
            b.push_uci(u)
        self.assertEqual(b.fen(), data["fen"])
        self.assertEqual(len(data["moves"]), 2)
        self.assertEqual(data["tal_move"]["by"], "tal")

    def test_black(self):
        s = self.start("black").json()
        self.assertEqual(len(s["moves"]), 1)
        self.assertEqual(s["tal_move"]["by"], "tal")

    def test_position_analyze(self):
        before = self.calls
        r = self.client.get("/analyze", headers=self.h, params={"fen": chess.STARTING_FEN})
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertIn("best", data)
        self.assertIn("uci", data)
        self.assertTrue(str(data.get("source", "")).startswith("DSC_ADAPTIVE") or data.get("source") == "BOOK_TAL_HISTORICAL")
        self.assertGreater(self.calls, before)
        r2 = self.client.post("/analyze", headers=self.h, json={"fen": chess.STARTING_FEN})
        self.assertEqual(r2.status_code, 200)
        self.assertIn("uci", r2.json())

    def test_completed_aggregate_only(self):
        r = self.client.post(
            "/review",
            headers=self.h,
            json={"pgn": "1. f3 e5 2. g4 Qh4# 0-1", "max_positions": 1},
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["positions_reviewed"], 1)
        for k in ("review", "best", "uci", "candidates", "fen"):
            self.assertNotIn(k, r.json())
        self.assertEqual(self.client.post("/review", headers=self.h, json={"pgn": "1. e4 *"}).status_code, 400)

    def test_rollback(self):
        def fail(b):
            raise ValueError("test")

        c = TestClient(create_app(fail, self.key))
        s = c.post("/practice/new", headers=self.h, json={}).json()
        self.assertEqual(
            c.post("/practice/move", headers=self.h, json={"game_id": s["game_id"], "move": "e2e4"}).status_code,
            503,
        )
        self.assertEqual(c.get("/session/" + s["game_id"], headers=self.h).json()["moves"], [])


if __name__ == "__main__":
    unittest.main()
