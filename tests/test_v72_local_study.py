"""Regression coverage for the separate local-only FEN study service."""
import unittest
from types import SimpleNamespace
import chess
from fastapi.testclient import TestClient
from tal.v72_local_study import create_app


class Policy:
    last_depth = 4

    def __init__(self):
        self.calls = 0

    def weights(self, board):
        self.calls += 1
        moves = [m.uci() for m in board.legal_moves]
        return {u: 1 / len(moves) for u in moves}

    def predict(self, boards):
        return [SimpleNamespace(wdl=SimpleNamespace(win=.5, draw=.3, loss=.2))
                for _ in boards]


class Tests(unittest.TestCase):
    def setUp(self):
        self.policy = Policy()
        self.key = "local-test-key-123456"
        self.app = create_app(self.policy, self.key)
        self.client = TestClient(self.app, base_url="http://127.0.0.1",
                                 client=("127.0.0.1", 50000))
        self.h = {"X-API-Key": self.key}

    def get(self, fen=chess.STARTING_FEN, headers=None):
        return self.client.get("/analyze", params={"fen": fen},
                               headers=self.h if headers is None else headers)

    def test_inference_and_schema(self):
        r = self.get()
        self.assertEqual(r.status_code, 200)
        data = r.json()
        board = chess.Board()
        self.assertIn(chess.Move.from_uci(data["uci"]), board.legal_moves)
        self.assertEqual(data["best"], board.san(chess.Move.from_uci(data["uci"])))
        self.assertEqual(data["moves"], data["candidates"])
        self.assertEqual(len(data["moves"]), 5)
        self.assertAlmostEqual(data["eval"], .65)
        self.assertEqual(self.policy.calls, 1)
        self.assertEqual(r.headers["cache-control"], "no-store")

    def test_auth_validation_and_terminal(self):
        self.assertEqual(self.get(headers={}).status_code, 401)
        self.assertEqual(self.get("bad").status_code, 400)
        b = chess.Board()
        for u in ("f2f3", "e7e5", "g2g4", "d8h4"):
            b.push_uci(u)
        data = self.get(b.fen()).json()
        self.assertIsNone(data["best"])
        self.assertEqual(data["moves"], [])
        self.assertEqual(data["eval"], 0)
        self.assertEqual(self.policy.calls, 0)

    def test_v4_study_route_compatibility(self):
        default = self.client.get("/analyze", headers=self.h)
        self.assertEqual(default.status_code, 200)
        self.assertEqual(default.json(), self.get().json())
        board = chess.Board()
        board.push_uci("e2e4")
        expected = self.get(board.fen()).json()
        payload = {"fen": chess.STARTING_FEN, "moves": ["e2e4"]}
        for route in ("/study", "/analyze"):
            r = self.client.post(route, json=payload, headers=self.h)
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json(), expected)
            self.assertEqual(r.headers["cache-control"], "no-store")
            self.assertEqual(self.client.post(route, json=payload).status_code, 401)
            self.assertEqual(self.client.post(route, json={"moves": ["e2e5"]},
                                              headers=self.h).status_code, 400)
            self.assertEqual(self.client.post(route, json=payload,
                headers={**self.h, "Origin": "https://example.com"}).status_code, 403)

    def test_remote_and_browser_rejected(self):
        remote = TestClient(self.app, base_url="http://127.0.0.1",
                            client=("203.0.113.1", 50000))
        self.assertEqual(remote.get("/analyze", params={"fen": chess.STARTING_FEN},
                                    headers=self.h).status_code, 403)
        for h in ("Origin", "X-Forwarded-For", "Forwarded"):
            self.assertEqual(self.get(headers={**self.h, h: "external"}).status_code, 403)
        self.assertEqual(self.policy.calls, 0)


if __name__ == "__main__":
    unittest.main()
