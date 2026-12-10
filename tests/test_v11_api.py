import unittest
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import chess
from fastapi.testclient import TestClient
from tal.v11_api import create_app


class Policy:
    last_source = "TEST_POLICY"
    last_stats = {}
    last_policy = .5

    def __init__(self):
        self.calls = []

    def select(self, board, mode, seed):
        self.calls.append((board.copy(stack=True), mode, seed))
        return sorted(m.uci() for m in board.legal_moves)[0]


class APITests(unittest.TestCase):
    def setUp(self):
        self.policy = Policy()
        self.headers = {"X-API-Key": "private-test-key-123456"}
        self.client = TestClient(create_app(self.policy, self.headers["X-API-Key"],
                                           cors_origins=["https://www.chess.com"]))

    def test_modes_reach_policy_and_preserve_history(self):
        board = chess.Board()
        history = ["e2e4", "c7c5", "g1f3"]
        for u in history:
            board.push_uci(u)
        for mode in ("bullet", "blitz", "rapid", "classical"):
            r = self.client.post("/analyze", headers=self.headers,
                                 json={"fen": chess.STARTING_FEN, "moves": history,
                                       "expected_fen": board.fen(), "mode": mode})
            self.assertEqual(r.status_code, 200, r.text)
            d = r.json()
            self.assertEqual(d["time_control"], mode)
            self.assertEqual(d["history_plies"], 3)
            self.assertEqual(d["fen"], board.fen())
            self.assertIn(chess.Move.from_uci(d["uci"]), board.legal_moves)
            self.assertEqual(d["best"], board.san(chess.Move.from_uci(d["uci"])))
            self.assertEqual(self.policy.calls[-1][1], mode)
            self.assertEqual(self.policy.calls[-1][0].move_stack, board.move_stack)
            self.assertEqual(r.headers["cache-control"], "no-store")

    def test_history_mismatch_never_runs_model(self):
        r = self.client.post("/analyze", headers=self.headers,
                             json={"fen": chess.STARTING_FEN, "moves": ["e2e4"],
                                   "expected_fen": chess.STARTING_FEN})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.policy.calls, [])

    def test_mode_validation(self):
        for method in ("GET", "POST"):
            kwargs = {"params" if method == "GET" else "json":
                      {"fen": chess.STARTING_FEN, "mode": "unknown"}}
            self.assertEqual(self.client.request(method, "/analyze", headers=self.headers, **kwargs).status_code, 422)

    def test_repertoire_seed_reaches_policy_and_is_validated(self):
        seed='1234567890abcdef1234567890abcdef'
        r=self.client.post('/analyze',headers=self.headers,json={'fen':chess.STARTING_FEN,'repertoire_seed':seed})
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.policy.calls[-1][2],seed)
        for invalid in ('short','x'*65,'invalid seed with spaces'):
            self.assertEqual(self.client.post('/analyze',headers=self.headers,json={'fen':chess.STARTING_FEN,'repertoire_seed':invalid}).status_code,422)

    def test_auth_cors_and_health(self):
        origin = {"Origin": "https://www.chess.com"}
        r = self.client.get("/analyze", params={"fen": chess.STARTING_FEN}, headers=origin)
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.headers["access-control-allow-origin"], origin["Origin"])
        r = self.client.options("/analyze", headers={**origin,
                               "Access-Control-Request-Method": "POST",
                               "Access-Control-Request-Headers": "content-type,x-api-key"})
        self.assertEqual(r.status_code, 200)
        r = self.client.get("/analyze", params={"fen": chess.STARTING_FEN},
                            headers={"Authorization": "Bearer "+self.headers["X-API-Key"]})
        self.assertEqual(r.status_code, 200)
        health = self.client.get("/health").json()
        self.assertTrue(health["api_version"].startswith("11."))
        self.assertEqual(set(health["modes"]), {"bullet", "blitz", "rapid", "classical"})

    def test_terminal_vs_optional_draw(self):
        for fen, terminal in (("7k/6Q1/6K1/8/8/8/8/8 b - - 0 1", True),
                              ("7k/8/8/8/8/8/6RK/8 w - - 100 52", False)):
            r = self.client.get("/analyze", params={"fen": fen}, headers=self.headers)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["uci"] is None, terminal)
        self.assertEqual(len(self.policy.calls), 1)

    def test_session_remembers_mode(self):
        r = self.client.post("/practice/new", json={"mode": "bullet"}, headers=self.headers)
        self.assertEqual(r.status_code, 200)
        gid = r.json()["game_id"]
        r = self.client.post("/practice/move", json={"game_id": gid, "move": "e2e4"}, headers=self.headers)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["mode"], "bullet")
        self.assertEqual(self.policy.calls[-1][1], "bullet")

    def test_bad_positions_and_completed_review(self):
        for fen in ("invalid", "8/8/8/8/8/8/8/8 w - - 0 1"):
            self.assertEqual(self.client.get("/analyze", params={"fen": fen}, headers=self.headers).status_code, 400)
        r = self.client.post("/review", headers=self.headers,
                             json={"pgn": "1. f3 e5 2. g4 Qh4# 0-1", "max_positions": 1})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["positions_reviewed"], 1)

    def test_proven_fast_choices_bypass_the_policy(self):
        for fen,source,move in (
            ('8/8/8/8/8/1k6/r7/K7 w - - 0 1','FORCED','a1b1'),
            ('rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2','MATE_IN_ONE','d8h4')):
            r=self.client.get('/analyze',params={'fen':fen},headers=self.headers)
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(r.json()['source'],source)
            self.assertEqual(r.json()['uci'],move)
            self.assertEqual(r.json()['search']['evaluated_boards'],0)
        self.assertEqual(self.policy.calls,[])

    def test_forced_reply_does_not_queue_behind_neural_search(self):
        entered,release=threading.Event(),threading.Event()
        class BlockedPolicy(Policy):
            def select(self,board,mode,seed):
                entered.set()
                if not release.wait(4):
                    raise RuntimeError('test wait expired')
                return super().select(board,mode,seed)
        client=TestClient(create_app(BlockedPolicy(),self.headers['X-API-Key']))
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(client.get,'/analyze',params={'fen':chess.STARTING_FEN},headers=self.headers)
            try:
                self.assertTrue(entered.wait(2))
                started=time.monotonic()
                r=client.get('/analyze',params={'fen':'8/8/8/8/8/1k6/r7/K7 w - - 0 1'},headers=self.headers)
                self.assertEqual(r.status_code,200,r.text)
                self.assertEqual(r.json()['uci'],'a1b1')
                self.assertLess(time.monotonic()-started,1.)
            finally:
                release.set()
            self.assertEqual(future.result().status_code,200)


if __name__ == "__main__":
    unittest.main()
