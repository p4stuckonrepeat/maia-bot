import os
import random
import unittest
from unittest.mock import patch
from uuid import uuid4

import chess
from fastapi.testclient import TestClient

from .dsc_budget import Budget, controls, tier_for
from .dsc_native import create_app
from .test_dsc_native import Probe, KEY, ENV

FEN = "r1bq1rk1/ppp2ppp/2np1n2/2b1p3/2B1P3/2NP1N2/PPP2PPP/R1BQ1RK1 w - - 0 8"


class BudgetTests(unittest.TestCase):
    def test_limits(self):
        for best, loss, allowed in ((800,150,True), (-800,400,True), (801,200,False),
                                    (-801,200,False), (0,149,False), (0,401,False)):
            budget = Budget(1, 1, random.Random(1))
            scores = {"a2a3": best, "d3d4": best-loss}
            board = chess.Board(FEN)
            priors = dict.fromkeys(scores, -2.)
            self.assertEqual(budget.override(chess.Board(), scores, priors), (None, 1))
            result = budget.override(board, scores, priors)
            self.assertEqual(result, ("d3d4", 0) if allowed else (None, 1))
            self.assertEqual(budget.override(board, scores, priors), result)

    def test_session_api(self):
        def evaluate(board):
            return {"a2a3": 20, "d3d4": -220, "a2a4": -500}
        body = dict(fen=FEN, personality="tal", target_elo=1800, strength_mode="custom",
                    session_id=str(uuid4()), session_game_number=1, time_control="rapid")
        with patch.dict(os.environ, ENV), patch.object(Budget, "draw", return_value=Budget(
                1, 1, random.Random(5))) as draw, TestClient(create_app(Probe(), evaluator=evaluate)) as c:
            def post(**changes):
                r = c.post("/move", json=body | changes, headers=KEY)
                self.assertEqual(r.status_code, 200, r.text)
                return r.json()
            for _ in range(2):
                reply = post()
                self.assertTrue(reply["blunder_fired"])
                self.assertEqual(reply["blunder_budget_remaining"], 0)
                self.assertEqual((reply["uci"], reply["delta_cp"]), ("d3d4", 240))
            draw.assert_called_once()
            reply = post(fen=FEN.replace("0 8", "0 9").replace("PPP2PPP", "PPP2PP1"))
            self.assertFalse(reply["blunder_fired"])
            # With budget exhausted, the natural DSC choice remains eligible.
            self.assertIn(reply["uci"], reply["candidates"])
            for changes in (dict(target_elo=3200), dict(session_id=None)):
                reply = post(**changes)
                self.assertIsNone(reply["blunder_budget_remaining"])
                self.assertFalse(reply["blunder_fired"])

    def test_phase_pressure(self):
        self.assertIsNone(tier_for(3200))
        self.assertEqual(tier_for(1650), "1600")
        normal = controls(chess.Board(FEN), "1800", 1, 1, False)
        self.assertEqual(normal, ("middlegame", 268, 1.275, .106))
        self.assertGreater(controls(chess.Board(FEN), "1800", 2.5, 1, False)[2], normal[2])
