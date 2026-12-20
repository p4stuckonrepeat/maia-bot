import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import chess
from fastapi.testclient import TestClient

from .dsc_native import create_app
from .history import replay_position

KEY = {"X-Move-Key": "local-test-only"}
ENV = {"MOVE_KEY": "local-test-only", "DSC_NATIVE_THREADS": "1"}
START = chess.STARTING_FEN
LINE = ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6", "b5a4"]
BOARD = replay_position(START, LINE)
BODY = {"fen": BOARD.fen(), "personality": "hiraku", "target_elo": 3200,
        "mode": "raw", "time_control": "bullet", "seed": 123,
        "history": {"root_fen": START, "moves": LINE}}


class Probe:
    def __init__(self):
        self.calls = []

    def predict(self, board, *, time_control):
        self.calls.append((board.fen(), tuple(m.uci() for m in board.move_stack), time_control))
        return SimpleNamespace(
            log_priors={m.uci(): -float(i) / 2 for i, m in enumerate(board.legal_moves)},
            model_id="dsc-23m", history_plies=len(board.move_stack), time_control=time_control,
        )


class DSCNative(unittest.TestCase):
    def test_auth_history_control_and_cors(self):
        probe = Probe()
        with patch.dict(os.environ, ENV), TestClient(create_app(probe)) as client:
            info = client.get("/health").json()
            self.assertEqual(info["selector"], "chessds-dsc-v1")
            self.assertEqual(info["history_max_plies"], 7)
            self.assertFalse(info["uses_stockfish"])
            self.assertEqual(info["verified_profiles"], ["hiraku", "tal"])
            probe.calls.clear()
            preflight = client.options("/move", headers={
                "Origin": "https://www.chess.com", "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type, X-Move-Key",
            })
            self.assertEqual(preflight.headers["Access-Control-Allow-Origin"], "https://www.chess.com")
            self.assertEqual(client.post("/move", json=BODY).status_code, 401)
            self.assertEqual(client.post("/move", headers=KEY, json=BODY | {"fen": START}).status_code, 422)
            self.assertEqual(client.post("/move", headers=KEY, json=BODY | {"time_control": "classical"}).status_code, 422)
            self.assertEqual(client.post("/move", headers=KEY, json=BODY | {"target_elo": 2720}).status_code, 422)
            self.assertEqual(probe.calls, [])
            self.assertEqual(client.post("/precompute", headers=KEY, json=BODY).json()["cached"], False)
            self.assertEqual(probe.calls, [])
            result = client.post("/move", headers=KEY, json=BODY)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(probe.calls, [(BOARD.fen(), tuple(LINE), "bullet")])
            self.assertEqual(result.headers["X-Pipeline"], "chessds-dsc-v1")
            data = result.json()
            self.assertEqual((data["src"], data["model"], data["history_plies"]),
                             ("chessds", "dsc-23m", 7))
            self.assertEqual(data["search_calls"], 0)
            self.assertIsNone(data["cp"])
            self.assertTrue(BOARD.is_legal(chess.Move.from_uci(data["uci"])))
            self.assertIn(data["uci"], data["candidates"])
            self.assertLessEqual(len(data["candidates"]), 6)
            self.assertTrue(all(BOARD.is_legal(chess.Move.from_uci(u)) for u in data["candidates"]))
            legacy = BODY | {"fen": START, "personality": "tal", "target_elo": 2720, "mode": "signature"}
            del legacy["history"], legacy["time_control"]
            result = client.post("/move", headers=KEY, json=legacy)
            self.assertEqual(result.json()["history_plies"], 0)
            self.assertEqual(result.json()["time_control"], "rapid")
            self.assertEqual(probe.calls[-1], (START, (), "rapid"))

    @unittest.skipUnless(os.getenv("REAL_DSC") == "1", "requires pinned DSC weights")
    def test_real_model_on_fresh_black_midgame_both_profiles_no_subprocess(self):
        import torch
        from .dsc_policy import DSCPolicy
        torch.set_num_threads(1)
        with patch.dict(os.environ, ENV), \
                patch("subprocess.Popen", side_effect=AssertionError("No subprocess needed")), \
                TestClient(create_app(DSCPolicy())) as client:
            for profile, target, mode, control in (("tal", 2720, "signature", "rapid"),
                                                  ("hiraku", 3200, "raw", "bullet")):
                req = BODY | dict(personality=profile, target_elo=target, mode=mode, time_control=control)
                r = client.post("/move", headers=KEY, json=req)
                self.assertEqual(r.status_code, 200, r.text)
                data = r.json()
                self.assertEqual((data["personality"], data["time_control"], data["history_plies"]),
                                 (profile, control, 7))
                self.assertEqual((data["uses_stockfish"], data["search_calls"]), (False, 0))
                self.assertTrue(BOARD.is_legal(chess.Move.from_uci(data["uci"])))
