import os
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import chess
from fastapi.testclient import TestClient

from profiles import server as api
from profiles.openings import sample_line
from profiles.difficulty import clock_factor, game_for
from profiles.vet import base_k, vet


class Variation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, MOVE_KEY="", FORM_FILE=tmp.name + "/form.json")
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(api.app)
        self.body = dict(fen=chess.STARTING_FEN, personality="tal", target_elo=2720,
                         session_id=str(uuid4()), session_game_number=1)

    def move(self, **changes):
        result = self.client.post("/move", json=self.body | changes)
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def test_game(self):
        with patch("profiles.difficulty.random.random", side_effect=[.29, .3]):
            self.assertEqual(self.move()["game_mode"], "reduced")
            self.assertEqual(self.move()["game_mode"], "reduced")
            self.assertEqual(self.move(session_game_number=2)["game_mode"], "normal")

    def test_clock(self):
        self.assertEqual([clock_factor(t) for t in (None, 60001, 60000, 30000, 29999,
                                                    10000, 9999, 3000, 2999)],
                         [1, 1, 1.5, 1.5, 2.5, 2.5, 4, 4, 8])
        with patch.object(api, "select", return_value=("e2e4", [], 1, 0)) as select:
            r = self.move(session_id=None, clock_ms=2000)
            self.assertEqual(r["clock_multiplier"], 8)
            self.assertEqual(select.call_args.kwargs["k"], 480)
            self.move(session_id=None, session_game_number=None)
            self.assertIsNone(select.call_args.kwargs["k"])

    def test_form(self):
        value = self.client.get("/admin/form_multiplier").json()["form_multiplier"]
        self.assertTrue(.75 <= value <= 1.35)
        with patch("profiles.difficulty.random.uniform", side_effect=AssertionError):
            self.assertEqual(self.move()["form_multiplier"], value)

    def test_rating(self):
        self.assertEqual(self.move(account_rating=1850)["effective_target"], 2000)
        self.assertEqual(self.move(account_rating=3000)["effective_target"], 2720)
        self.assertEqual(base_k(1700), 350)
        self.assertEqual(base_k(900), 400)
        self.assertEqual(vet({"a": 1, "b": 1}, {"a": 0, "b": -250}, 3200, k=250)[1], 2)

    def test_opening(self):
        for profile in ("tal", "hiraku"):
            game = game_for(uuid4(), 0)
            board = chess.Board()
            first = game.opening(profile, board)
            self.assertTrue(first)
            self.assertEqual(first, game.opening(profile, board))
            for move in sample_line(profile, board, game.seed).values():
                self.assertEqual(game.opening(profile, board), move)
                board.push_uci(move)
            self.assertIsNone(game.opening(profile, chess.Board("7k/8/8/8/4P3/8/1K6/8 w - - 0 1")))
            self.assertIsNone(game.opening(profile, chess.Board()))

    def test_free_move(self):
        board = chess.Board("7k/8/8/8/4P3/8/1K6/8 w - - 0 1")
        lines = [([m], -100 * i) for i, m in enumerate(board.legal_moves)]
        weights = {pv[0].uci(): 1 for pv, _ in lines}
        with patch.object(api, "policy") as policy, patch.object(api, "search", return_value=lines) as search, \
                patch.object(api, "distribution", return_value=weights), \
                patch.object(api, "daily_form", return_value=1.2), \
                patch("profiles.difficulty.random.random", return_value=.1):
            policy.filename.return_value = "test.pt"
            policy.logits.cache_info.return_value.hits = 0
            result = self.client.post("/move", json=self.body | dict(
                fen=board.fen(), pipeline_version="maia_sample_vet", clock_ms=30000,
                account_rating=1550))
            self.assertEqual(result.status_code, 200)
            self.assertEqual(search.call_args.args[1], 1700)
            self.assertEqual(result.headers["X-K-Cp"], "450")
            self.assertEqual(result.headers["X-Survivors"], "5")
            self.assertEqual(result.json()["src"], "maia")
