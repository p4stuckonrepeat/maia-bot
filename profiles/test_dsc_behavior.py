"""Adapter coverage for timing, session conditioning and quality interventions."""

import math
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import chess
from fastapi.testclient import TestClient

from . import dsc_behavior as human
from .dsc_native import create_app
from .practice_http import Request
from .test_dsc_native import ENV, KEY, Probe


class BehaviorTests(unittest.TestCase):
    def test_quality_boundaries_cooldown_and_retry(self):
        board = chess.Board()
        move = chess.Move.from_uci("e2e4")
        priors = {"e2e4": math.log(0.7), "d2d4": math.log(0.2), "a2a3": math.log(0.1)}
        for gap, expected in ((250, move), (251, chess.Move.from_uci("d2d4"))):
            game = human.Game()
            scores = {"e2e4": -gap, "d2d4": 0, "a2a3": 300}
            result = human.guard(board, move, scores, priors, game)
            self.assertEqual(result[0], expected)
            self.assertEqual(human.guard(board, move, scores, priors, game), result)
            board.fullmove_number = 2
            if gap > 250:
                self.assertFalse(human.guard(board, move, scores, priors, game)[1])
            board.fullmove_number = 1
        game = human.Game()
        self.assertFalse(
            human.guard(board, move, {"e2e4": -900, "d2d4": -301}, priors, game)[1]
        )

    def test_session_limit_and_pause(self):
        req = Request(
            fen=chess.STARTING_FEN,
            personality="tal",
            target_elo=1800,
            session_id=uuid4(),
            session_game_number=1,
            initial_clock_ms=300000,
        )
        sitting, game, _offset = human.behavior(req)
        self.assertTrue(5 <= sitting.session.limit <= 15)
        self.assertEqual(game.initial_ms, 300000)
        self.assertEqual(game.pause, 0)
        for i in range(2, sitting.session.limit + 1):
            req.session_game_number = i
            _, game, _ = human.behavior(req)
            self.assertTrue(5 <= game.pause <= 40)
        req.session_game_number += 1
        self.assertIsNone(human.behavior(req)[1])

    def test_memory_retries_recognition_and_mood(self):
        key = uuid4()
        body = {
            "fen": chess.STARTING_FEN,
            "personality": "tal",
            "target_elo": 1800,
            "session_id": str(key),
            "session_game_number": 1,
            "time_control": "rapid",
        }
        with (
            patch.dict(os.environ, ENV | {"DSC_HUMAN_TIMING": "0"}),
            patch("profiles.dsc_native.sample_think_time", return_value=0.2),
            TestClient(create_app(Probe())) as client,
        ):

            def post(**fields):
                response = client.post("/move", json=body | fields, headers=KEY)
                self.assertEqual(response.status_code, 200, response.text)
                return response.json()

            first = post()
            self.assertEqual(post(seed=11)["memory"], first["memory"])
            sitting = human.SITTINGS[str(key)]
            line = sitting.games[1].lines["tal", chess.WHITE]
            self.assertEqual(sum(line.seen.values()), 1)
            line.rng.seed(1)
            fen = chess.STARTING_FEN.replace("0 1", "24 13")
            again = post(fen=fen)
            self.assertEqual(again["think_time_ms"], 600)
            self.assertTrue(again["memory"]["plan_reused"])
            self.assertEqual(post(fen=fen, time_control="bullet")["think_time_ms"], 0)
            for _ in range(2):
                new = post(session_game_number=2, previous_game_result="win")
                self.assertEqual(new["memory"]["plan_age"], 1)
            self.assertEqual(sitting.styles["tal"].mood_delta, 0.02)

    def test_bullet_error_bypasses_corrections(self):
        from .test_dsc_budget import FEN
        chosen = chess.Move.from_uci("d3d4")
        body = dict(fen=FEN, personality="tal", target_elo=1800,
                    session_id=str(uuid4()), session_game_number=1, time_control="bullet")
        with (
            patch.dict(os.environ, ENV),
            patch("profiles.dsc_native.maybe_blunder", return_value=chosen) as schedule,
            patch("profiles.dsc_native.human.guard", side_effect=AssertionError),
            TestClient(create_app(Probe(), evaluator=lambda b: {"a2a3":20,"d3d4":-220})) as client,
        ):
            for _ in range(2):
                result = client.post("/move", json=body, headers=KEY)
                self.assertEqual(result.status_code, 200, result.text)
                reply = result.json()
                self.assertEqual(reply["uci"], "d3d4")
                self.assertTrue(reply["blunder_fired"])
                self.assertEqual(reply["think_time_ms"], 0)
            schedule.assert_called_once()

    def test_bullet_skips_both_delays(self):
        body = {
            "fen": chess.STARTING_FEN,
            "personality": "tal",
            "target_elo": 1800,
            "strength_mode": "custom",
            "session_id": str(uuid4()),
        }
        with (
            patch.dict(os.environ, ENV | {"DSC_HUMAN_TIMING": "1"}),
            patch("profiles.dsc_native.sample_think_time", side_effect=AssertionError),
            patch("profiles.dsc_native.asyncio") as loop,
            TestClient(create_app(Probe())) as client,
        ):
            loop.sleep.side_effect = AssertionError
            for number, options in enumerate(
                ({}, {"mode": "signature", "time_control": "bullet"}), 1
            ):
                payload = body | options | {"session_game_number": number}
                response = client.post("/move", json=payload, headers=KEY)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["think_time_ms"], 0)
                self.assertEqual(response.json()["session_pause_seconds"], 0)

    def test_instant_archive_both_colors_and_profiles(self):
        probe = Probe()
        with patch.dict(os.environ, ENV | {"DSC_HUMAN_TIMING":"1"}), TestClient(create_app(probe)) as client:
            start_calls = len(probe.calls)
            for profile in ("tal","hiraku"):
                board = chess.Board()
                for _ in range(2):
                    body = dict(fen=board.fen(), personality=profile, target_elo=2720,
                                time_control="rapid", instant_book=True, seed=1)
                    data = client.post("/move", json=body, headers=KEY).json()
                    self.assertEqual(data["selector"], "book")
                    self.assertEqual(data["think_time_ms"], 0)
                    board.push_uci(data["uci"])
            self.assertEqual(len(probe.calls), start_calls)
            for number in (1, 2):
                body.update(personality="tal", fen=chess.STARTING_FEN,
                            session_id=body.get("session_id",str(uuid4())), session_game_number=number)
                data = client.post("/move", json=body, headers=KEY).json()
                self.assertEqual(data["think_time_ms"], 0)
                self.assertEqual(data["session_pause_seconds"], 0)

    def test_http_delays_and_conditioning(self):
        body = {
            "time_control": "rapid",
            "fen": chess.STARTING_FEN.replace("0 1", "24 13"),
            "personality": "tal",
            "target_elo": 1800,
            "strength_mode": "custom",
            "session_id": str(uuid4()),
            "session_game_number": 1,
        }
        with (
            patch.dict(os.environ, ENV | {"DSC_HUMAN_TIMING": "1"}),
            patch("profiles.dsc_native.sample_think_time", return_value=0.03),
            TestClient(create_app(Probe())) as client,
        ):
            response = client.post("/move", json=body, headers=KEY)
            self.assertEqual(response.status_code, 200, response.text)
            data = response.json()
            self.assertGreaterEqual(data["response_ms"], 25)
            self.assertEqual(data["think_time_ms"], 30)
            self.assertLessEqual(data["dsc_mover_elo"], data["effective_target"])
            self.assertTrue(0 <= data["complexity"] <= 1)
            retry = client.post("/move", json=body, headers=KEY).json()
            self.assertEqual(retry["session_elo_offset"], data["session_elo_offset"])
            self.assertEqual(retry["think_time_ms"], 30)


if __name__ == "__main__":
    unittest.main()
