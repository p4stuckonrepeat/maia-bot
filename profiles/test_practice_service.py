import os
import unittest
from unittest.mock import patch

import chess
from fastapi.testclient import TestClient

from profiles import server as api

FEN = "r1bq1rk1/ppp2ppp/2np1n2/2b1p3/2B1P3/2NP1N2/PPP2PPP/R1BQ1RK1 w - - 0 8"


class PracticeService(unittest.TestCase):
    def test_is_opt_in_and_mode_limited(self):
        for mode, value in (("demo", "0"), ("rated-target", "1")):
            with patch.object(api, "MODE", mode), patch.dict(os.environ, ENABLE_LOCAL_PRACTICE=value, WARM_PROFILES="0"):
                with TestClient(api.app) as client:
                    res = client.post("/practice/move", json={"personality": "tal", "fen": FEN})
                self.assertEqual(res.status_code, 404)

    @unittest.skipUnless(os.getenv("REAL_MODELS"), "set REAL_MODELS=1 and install models/Stockfish")
    def test_real_checkpoints_and_bounded_search(self):
        with patch.dict(os.environ, ENABLE_LOCAL_PRACTICE="1", MOVE_KEY="fixture-local"), \
                TestClient(api.app) as client:
            response = client.post("/practice/move", json={"personality": "tal", "fen": FEN})
            self.assertEqual(response.status_code, 401)
            headers = {"X-Move-Key": "fixture-local"}
            results = {}
            for profile, model in (("tal", "tal.half.pt"), ("hiraku", "hikaru.half.pt")):
                response = client.post("/practice/move", json={"personality": profile, "fen": FEN},
                                       headers=headers)
                self.assertEqual(response.status_code, 200, response.text)
                row = results[profile] = response.json()
                self.assertEqual(row["model"], model)
                self.assertEqual(row["selector"], "profile-first-v1")
                self.assertTrue(chess.Board(FEN).is_legal(chess.Move.from_uci(row["uci"])))
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertLessEqual(row["search_calls"], 2)
                self.assertLessEqual(row["reviewed_roots"], 7)
                if row["source"] == "maia":
                    self.assertIn(row["uci"], row["shortlist"])
                else:
                    self.assertEqual(row["source"], "engine_guard")
                    self.assertTrue(row["guard_reason"])
            resident = client.get("/health").json()["resident_profiles"]
            self.assertEqual(set(resident), {"tal", "hiraku"})
            self.assertNotEqual(results["tal"]["shortlist"], results["hiraku"]["shortlist"])
