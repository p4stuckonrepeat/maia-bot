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

    def test_v4_health_and_study_contract(self):
        h = self.client.get("/health").json()
        self.assertEqual(h["study"], "POST /study")
        self.assertTrue(h["auth"])
        self.assertTrue(h["api_version"].startswith("7.1"))
        r = self.client.post("/study", headers=self.h, json={"moves": ["e2e4"]})
        self.assertEqual(r.status_code, 200)
        b = chess.Board()
        b.push_uci("e2e4")
        self.assertIn(chess.Move.from_uci(r.json()["uci"]), b.legal_moves)

    def test_v4_typed_analyze_validation(self):
        for body in ({"fen": None}, {"moves": "e2e4"}, {"pgn": ""}, {"pgn": "1. e4 *", "max_positions": 9}, {"unknown": 1}):
            self.assertEqual(self.client.post("/analyze", headers=self.h, json=body).status_code, 422)
        self.assertEqual(self.client.post("/analyze", headers=self.h, json={"pgn": "1. e4 *"}).status_code, 400)
        self.assertEqual(self.client.post("/analyze", json={"fen": chess.STARTING_FEN}).status_code, 401)

    def test_v4_completed_review_contract(self):
        pgn = "1. f3 e5 2. g4 Qh4# 0-1"
        r = self.client.post("/analyze", headers=self.h, json={"pgn": pgn})
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["positions_reviewed"], 4)
        self.assertEqual(len(data["review"]), 4)
        self.assertEqual(data["matches"], sum(x["matches_tal"] for x in data["review"]))
        self.assertEqual(set(data["review"][0]), {"ply", "played", "matches_tal", "source"})
        self.assertNotIn("review", self.client.post("/review", headers=self.h, json={"pgn": pgn}).json())

    def test_v4_cors(self):
        r = self.client.options("/analyze", headers={
            "Origin": "https://example.com",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type,x-api-key",
        })
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["access-control-allow-origin"], "*")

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
