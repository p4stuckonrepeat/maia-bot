import os
import unittest
from unittest.mock import patch

import chess
from fastapi.testclient import TestClient

from profiles.practice_api import create_app

START = chess.STARTING_FEN


class FakePolicy:
    def __init__(self):
        self.calls = []

    def logits(self, profile, fen, history=None, *, use_opening_cache=True):
        self.calls.append((profile, fen, history, use_opening_cache))
        board = chess.Board(fen)
        favorite = ({"tal": "g1f3", "hiraku": "f1c4"} if board.turn else
                    {"tal": "b8c6", "hiraku": "g8f6"})[profile]
        return {move.uci(): 0. if move.uci() == favorite else -10.
                for move in board.legal_moves}

    def filename(self, profile):
        return {"tal": "tal.half.pt", "hiraku": "hikaru.half.pt"}[profile]


class NativePracticeAPI(unittest.TestCase):
    def test_move_contract_and_history_for_both_profiles_no_subprocess(self):
        policy = FakePolicy()
        req = {"fen": START, "moves": ["e2e4", "e7e5"]}
        board = chess.Board()
        for uci in req["moves"]:
            board.push_uci(uci)
        with TestClient(create_app(policy), base_url="http://localhost") as client, \
                patch.dict(os.environ, MOVE_KEY="fixture-local", STOCKFISH="/does/not/exist"), \
                patch("subprocess.Popen", side_effect=AssertionError("No subprocess")):
            self.assertEqual(client.post("/practice/move", json=req | {"personality": "tal"}).status_code, 401)
            for profile, raw in (("tal", "g1f3"), ("hiraku", "f1c4")):
                res = client.post("/practice/move", json=req | {"personality": profile},
                                  headers={"X-Move-Key": "fixture-local"})
                self.assertEqual(res.status_code, 200, res.text)
                row = res.json()
                self.assertEqual(row["raw_uci"], raw)
                self.assertTrue(board.is_legal(chess.Move.from_uci(row["uci"])))
                self.assertEqual(row["model"], policy.filename(profile))
                self.assertEqual(row["history_plies"], 2)
                self.assertEqual(row["search_calls"], 0)
                self.assertIsNone(row["delta_cp"])
                self.assertEqual(res.headers["Cache-Control"], "no-store")
            self.assertFalse(client.get("/health").json()["uses_stockfish"])
            self.assertEqual(client.get("/health", headers={"Host": "other.example"}).status_code, 400)
        self.assertEqual([row[0] for row in policy.calls], ["tal", "hiraku"])
        for _, fen, history, cache in policy.calls:
            self.assertEqual(fen, board.fen())
            self.assertEqual(history, (START, tuple(req["moves"])))
            self.assertFalse(cache)

    def test_mate_and_fivefold_repetition_use_board_rules(self):
        req = {"fen": START, "personality": "tal", "mode": "coached"}
        with TestClient(create_app(FakePolicy()), base_url="http://localhost") as client, \
                patch.dict(os.environ, MOVE_KEY=""), \
                patch("subprocess.Popen", side_effect=AssertionError("No subprocess")):
            mate = client.post("/practice/move", json=req | {"moves": ["f2f3", "e7e5", "g2g4"]})
            self.assertEqual(mate.status_code, 200, mate.text)
            self.assertEqual(mate.json()["uci"], "d8h4")
            self.assertEqual(mate.json()["guard_reason"], "mate_in_one")
            repeated = ["g1f3", "g8f6", "f3g1", "f6g8"] * 4
            self.assertEqual(client.post("/practice/move", json=req | {"moves": repeated}).status_code, 422)
            self.assertEqual(client.post("/practice/move", json=req | {"moves": [*repeated, "e2e4"]}).status_code, 422)
            self.assertEqual(client.post("/practice/move", json=req | {"moves": ["0000"]}).status_code, 422)

    @unittest.skipUnless(os.getenv("REAL_MODELS") == "1", "requires installed real Maia models")
    def test_real_checkpoints_without_stockfish(self):
        # Warm the Python imports before forbidding process creation; inference
        # and both HTTP requests below must still work with no subprocess.
        import profiles.policy  # noqa: F401

        req = {"fen": START, "moves": ["e2e4", "e7e5"]}
        with TestClient(create_app(), base_url="http://localhost") as client, \
                patch.dict(os.environ, MOVE_KEY="", STOCKFISH="/does/not/exist"), \
                patch("subprocess.Popen", side_effect=AssertionError("No subprocess")):
            for profile, name in (("tal", "tal.half.pt"), ("hiraku", "hikaru.half.pt")):
                res = client.post("/practice/move", json=req | {"personality": profile})
                self.assertEqual(res.status_code, 200, res.text)
                self.assertEqual(res.json()["model"], name)
                self.assertEqual(res.json()["search_calls"], 0)
            self.assertEqual(set(client.get("/health").json()["verified_profiles"]), {"tal", "hiraku"})
