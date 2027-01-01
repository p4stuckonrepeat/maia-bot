import json
import os
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

import chess
from fastapi.testclient import TestClient

from bot.session import SessionConfig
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
    def __init__(self, step=0.5):
        self.calls = []
        self.rating_inputs = []
        self.step = step

    def predict(self, board, *, time_control, mover_elo=2578):
        self.rating_inputs.append(mover_elo)
        self.calls.append((board.fen(), tuple(m.uci() for m in board.move_stack), time_control))
        return SimpleNamespace(
            log_priors={m.uci(): -i * self.step for i, m in enumerate(board.legal_moves)},
            model_id="dsc-23m", history_plies=len(board.move_stack), time_control=time_control,
        )


class DSCNative(unittest.TestCase):
    def test_isolated_player_samples_from_game_rng(self):
        from .players import Players

        env = ENV | {"PRACTICE_PLAYERS": "1", "TOBY_DIR": "fixture", "DSC_MAIA_PRIOR": "0"}
        with patch.dict(os.environ, env), patch("profiles.toby.Toby"), \
                TestClient(create_app(Probe())) as client:
            start = client.post("/practice/api/start", headers=KEY, json={})
            self.assertEqual(start.status_code, 200)
            state = start.json()
            body = {k: state[k] for k in ("session_id", "revision")}
            body["move"] = "e2e4"
            # A global draw would couple this turn to unrelated practice games.
            with patch("profiles.players.random.choices", side_effect=AssertionError), \
                    patch("profiles.players.random.uniform", side_effect=AssertionError), \
                    patch.object(Players, "prepare", return_value=None):
                reply = client.post("/practice/api/move", json=body)
            self.assertEqual(reply.status_code, 200, reply.text)
            self.assertEqual(reply.json()["revision"], state["revision"] + 1)
            board = chess.Board()
            board.push_uci(body["move"])
            self.assertTrue(board.parse_uci(reply.json()["last_move"]))

    def test_instant_practice_move_requires_requested_turn(self):
        from .players import Players
        from . import server_plans
        env = ENV | {"PRACTICE_PLAYERS":"1", "TOBY_DIR":"fixture", "DSC_MAIA_PRIOR":"0"}
        with patch.dict(os.environ, env), patch("profiles.toby.Toby"), TestClient(create_app(Probe())) as client:
            board = chess.Board()
            body = {"fen":board.fen(), "personality":"tal", "target_elo":2720,
                    "instant_book":True, "time_control":"rapid", "observed_positions":[],
                    "extension_policy":"chrome-ideas-1"}
            info = dict(known=1,think=0,pace=None,toby_used=False,adapter=None)
            with patch.object(Players,"pick",autospec=True,return_value=(chess.Move.from_uci("e2e4"),info)) as pick:
                self.assertEqual(client.post("/move",headers=KEY,json=body|{"side":"b"}).status_code,422)
                pick.assert_not_called()
                r = client.post("/move",headers=KEY,json=body|{"side":"w"})
                self.assertEqual(r.status_code,200,r.text)
                self.assertEqual(r.json()["uci"],"e2e4")
                pick.assert_called_once()
                with patch.object(server_plans,"build",return_value=[]) as build:
                    r = client.post("/premoves",headers=KEY,json=body|{"side":"b","plan_version":5})
                    self.assertEqual(r.status_code,200,r.text)
                    build.assert_called_once()
                del body["observed_positions"]
                self.assertEqual(client.post("/move",headers=KEY,json=body|{"side":"b","instant_book":False}).status_code,200)
                self.assertEqual(client.post("/move",headers=KEY,json=body).status_code,200)
                pick.reset_mock()
                board.push_san("e4")
                body.update(fen=board.fen(),observed_positions=[chess.STARTING_FEN])
                pick.return_value = (chess.Move.from_uci("e7e5"),info)
                self.assertEqual(client.post("/move",headers=KEY,json=body|{"side":"w"}).status_code,422)
                pick.assert_not_called()
                r = client.post("/move",headers=KEY,json=body|{"side":"b"})
                self.assertEqual(r.status_code,200,r.text)
                self.assertEqual(r.json()["uci"],"e7e5")
                pick.assert_called_once()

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
            self.assertEqual(client.post("/move", headers=KEY, json=BODY | {"target_elo": 2719}).status_code, 422)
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

MID = "4k2r/7p/p7/8/8/3N4/P6P/4K2R w - - 0 30"
OFF_BOOK_BODY = {"fen": MID, "personality": "hiraku", "mode": "raw", "seed": 123}


class DSCPracticeControls(unittest.TestCase):
    @contextmanager
    def server(self, probe=None):
        probe = Probe() if probe is None else probe
        # The real route uses a disk-backed per-UTC-day form store. Never use
        # a developer's existing default /tmp form value as a test fixture.
        with TemporaryDirectory() as directory:
            form_path = Path(directory) / "form.json"
            with patch.dict(os.environ, ENV | {"FORM_FILE": str(form_path)}), \
                    patch("subprocess.Popen", side_effect=AssertionError("No subprocess needed")), \
                    TestClient(create_app(probe)) as client:
                self.assertEqual(client.get("/health").json()["selector"], "chessds-dsc-v1")
                probe.calls.clear()
                probe.rating_inputs.clear()
                yield client, probe, form_path

    def post_move(self, client, body):
        result = client.post("/move", headers=KEY, json=body)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.headers["X-Pipeline"], "chessds-dsc-v1")
        data = result.json()
        self.assertEqual((data["src"], data["backend_selector"], data["model"]),
                         ("chessds", "chessds-dsc-v1", "dsc-23m"))
        self.assertEqual((data["uses_stockfish"], data["search_calls"], data["timing"]["search_ms"]),
                         (False, 0, 0))
        self.assertIsNone(data["cp"])
        self.assertIsNone(data["delta_cp"])
        self.assertEqual(data["game_k_cp"], round(data["game_k"]))
        self.assertEqual(data["game_k_unit"], "legacy-k-scale")
        board = chess.Board(body["fen"])
        self.assertTrue(board.is_legal(chess.Move.from_uci(data["uci"])))
        self.assertIn(data["uci"], data["candidates"])
        self.assertTrue(1 <= len(data["candidates"]) <= 6)
        self.assertTrue(all(board.is_legal(chess.Move.from_uci(uci)) for uci in data["candidates"]))
        return data

    def test_explicit_strength_clamp_interpolates_and_binds_the_sampler(self):
        with self.server() as (client, probe, _):
            requests = 0
            for profile in ("tal", "hiraku"):
                samples = {}
                for target in (1600, 1800, 2000, 2200, 2400, 2600, 2720, 3200):
                    with self.subTest(profile=profile, custom_target=target):
                        samples[target] = self.post_move(client, OFF_BOOK_BODY | {
                            "personality": profile, "target_elo": target, "strength_mode": "custom",
                        })
                        requests += 1
                        self.assertEqual(samples[target]["effective_target"], target)
                        self.assertEqual(samples[target]["dsc_mover_elo"], target)
                        self.assertEqual(probe.rating_inputs[-1], target)
                        self.assertEqual(samples[target]["strength_mode_applied"], "custom")
                # Exercise a board with graded artificial priors. A lower
                # requested target must change the live sampler, not just echo.
                self.assertGreater(samples[1600]["base_k"], samples[3200]["base_k"])
                self.assertGreater(samples[1600]["log_probability_gap"], samples[3200]["log_probability_gap"])
                self.assertGreater(len(samples[1600]["candidates"]), len(samples[3200]["candidates"]))
                for target, applied in ((3200, 1650), (1800, 1650), (1600, 1600)):
                    with self.subTest(profile=profile, requested=target):
                        data = self.post_move(client, OFF_BOOK_BODY | {
                            "personality": profile, "target_elo": target,
                            "account_rating": 1500, "strength_mode": "clamped",
                        })
                        requests += 1
                        self.assertEqual(data["requested_target"], target)
                        self.assertEqual(data["effective_target"], applied)
                        self.assertEqual(data["dsc_mover_elo"], applied)
                        self.assertEqual(probe.rating_inputs[-1], applied)
                        self.assertEqual(data["strength_mode_applied"], "clamped")
                        if target == applied:
                            self.assertIsNone(data.get("clamped_from"))
                            self.assertEqual(data["base_k"], samples[1600]["base_k"])
                        else:
                            self.assertEqual(data["clamped_from"], target)
                            self.assertGreater(samples[1600]["base_k"], data["base_k"])
                            self.assertGreater(data["base_k"], samples[1800]["base_k"])
            self.assertEqual(len(probe.calls), requests)  # one neural pass per move

    def test_clock_exact_boundaries_and_game_k_multiplier(self):
        with self.server() as (client, _, _):
            for clock, factor in (
                (None, 1.0), (60001, 1.0), (60000, 1.5), (30000, 1.5),
                (29999, 2.5), (10000, 2.5), (9999, 4.0), (5000, 4.0),
                (3000, 4.0), (2999, 8.0), (0, 8.0),
            ):
                with self.subTest(clock=clock):
                    req = OFF_BOOK_BODY | {"target_elo": 3200}
                    if clock is not None:
                        req["clock_ms"] = clock
                    data = self.post_move(client, req)
                    self.assertEqual(data["clock_multiplier"], factor)
                    self.assertEqual(data["game_mode"], "normal")
                    self.assertEqual(data["game_k"], data["base_k"])
                    self.assertAlmostEqual(data["effective_k"], data["game_k"] * factor)

    def test_legacy_and_partial_sessions_keep_neutral_defaults(self):
        with self.server() as (client, _, form_path):
            body = {"fen": START, "personality": "tal", "target_elo": 2720,
                    "pipeline_version": "maia_sample_vet", "style_version": "tuned-v1", "seed": 123}
            for partial in ({}, {"session_id": "5672512a-f0dc-4cee-b497-282852c69903"},
                            {"session_game_number": 1}):
                with self.subTest(partial=partial):
                    data = self.post_move(client, body | partial | {"account_rating": 1500})
                    self.assertEqual(data["effective_target"], 2720)
                    self.assertEqual(data["dsc_mover_elo"], 2578)
                    self.assertEqual(data["strength_mode_applied"], "custom")
                    self.assertIsNone(data.get("clamped_from"))
                    self.assertEqual(data["selector"], "profiles-v2")
                    self.assertEqual((data["time_control"], data["history_plies"]), ("bullet", 0))
                    self.assertEqual((data["game_mode"], data["opening_id"]), ("normal", ""))
                    self.assertEqual((data["clock_multiplier"], data["form_multiplier"]), (1.0, 1.0))
                    self.assertEqual(data["effective_k"], data["base_k"])
            for rating in ({}, {"account_rating": 0}):
                data = self.post_move(client, body | rating | {"strength_mode": "clamped"})
                self.assertEqual(data["effective_target"], 2720)
                self.assertIsNone(data.get("clamped_from"))
            self.assertFalse(form_path.exists(), "sessionless requests may not roll/write daily form")

    def test_game_roll_has_30_percent_cutoff_and_is_stable_on_retry(self):
        from . import dsc_session

        # Deterministic equal-width strata and both sides of the actual
        # cutoff. Only the roll digest is overridden, never opening plans.
        domain = 1 << 64
        threshold = (3 * domain) // 10
        draws = [((2 * i + 1) * domain) // 40 for i in range(20)]
        draws[5], draws[6] = threshold - 1, threshold
        original_digest = dsc_session._digest
        draws = iter(draws)
        seen = []

        def injected_digest(*parts):
            actual = original_digest(*parts)
            if parts[0] != "mode-v1":
                return actual
            draw = next(draws)
            seen.append(draw)
            return f"{draw:016x}" + actual[16:]

        session_id = "dbae6f67-be9b-44c8-ba95-3996298f44ba"
        with self.server() as (client, probe, _), patch.object(dsc_session, "_digest", injected_digest),                 patch("profiles.dsc_behavior.SessionConfig", return_value=SessionConfig(min_games=30, max_games=30)):
            reduced = 0
            for number in range(1, 21):
                body = OFF_BOOK_BODY | {"target_elo": 3200, "session_id": session_id,
                                        "session_game_number": number}
                data = self.post_move(client, body)
                expected = "reduced" if number <= 6 else "normal"
                self.assertEqual(data["game_mode"], expected)
                self.assertEqual(data["game_k"], 250 if expected == "reduced" else data["base_k"])
                reduced += data["game_mode"] == "reduced"
                retry = self.post_move(client, body | {"seed": 987, "clock_ms": 5000})
                self.assertEqual((retry["game_mode"], retry["game_k"]), (data["game_mode"], data["game_k"]))
                self.assertAlmostEqual(retry["effective_k"], retry["game_k"] * 4 * retry["form_multiplier"])
            self.assertEqual(reduced, 6)
            self.assertEqual(len(seen), 20)  # two requests per game, one roll
            self.assertEqual(len(probe.calls), 40)

    def test_daily_form_is_persisted_stable_until_utc_rollover(self):
        from . import dsc_session

        class Clock:
            value = datetime(2026, 12, 20, 23, 59, tzinfo=timezone.utc)

            @classmethod
            def now(cls, tz):
                if tz is not timezone.utc:
                    raise AssertionError("Daily form must use UTC")
                return cls.value

        # Mock only the two independent daily draws, not disk or the route.
        rolls = iter((0.82, 1.31))
        samples = []

        class Random:
            def uniform(self, low, high):
                samples.append((low, high))
                return next(rolls)

        with self.server() as (client, _, form_path), \
                patch.object(dsc_session, "datetime", Clock), \
                patch.object(dsc_session.random, "SystemRandom", Random):
            def get_form():
                reply = client.get("/admin/form_multiplier")
                self.assertEqual(reply.status_code, 200, reply.text)
                self.assertEqual(reply.headers["Cache-Control"], "no-store")
                value = reply.json()["form_multiplier"]
                self.assertTrue(.75 <= value <= 1.35)
                return value

            body = OFF_BOOK_BODY | {"target_elo": 3200,
                                    "session_id": "ec731982-abd4-4655-9645-896bc6927f49",
                                    "session_game_number": 1, "clock_ms": 5000}
            first = get_form()
            self.assertEqual(first, .82)
            self.assertIn("2026-12-20", json.loads(form_path.read_text()))
            self.assertEqual(get_form(), first)
            same_game = self.post_move(client, body)
            self.assertEqual(same_game["form_multiplier"], first)
            self.assertAlmostEqual(same_game["effective_k"], same_game["game_k"] * 4 * first)

            Clock.value += timedelta(minutes=2)
            second = get_form()
            self.assertEqual(second, 1.31)
            self.assertNotEqual(second, first)
            self.assertIn("2026-12-21", json.loads(form_path.read_text()))
            after_rollover = self.post_move(client, body)
            self.assertEqual(after_rollover["form_multiplier"], second)
            self.assertEqual(after_rollover["game_mode"], same_game["game_mode"])
            self.assertEqual(after_rollover["game_k"], same_game["game_k"])
            self.assertAlmostEqual(after_rollover["effective_k"], same_game["game_k"] * 4 * second)
            self.assertEqual(samples, [(.75, 1.35), (.75, 1.35)])

    def test_session_limits_replayable_archive_plans(self):
        from . import dsc_session

        session = UUID("f63d57f5-242a-4fb9-80a3-e6012b871223")
        with self.server(Probe(step=.03)) as (client, probe, _),                 patch("profiles.dsc_behavior.SessionConfig", return_value=SessionConfig(min_games=30, max_games=30)):
            requests = 0
            for profile in ("tal", "hiraku"):
                ids = set()
                plans = set()
                for number in range(1, 21):
                    body = {"fen": START, "personality": profile, "target_elo": 3200,
                            "session_id": str(session), "session_game_number": number, "seed": 123}
                    data = self.post_move(client, body)
                    requests += 1
                    self.assertEqual(data["selector"], "book")
                    self.assertEqual(data["uci"], data["candidates"][0])
                    self.assertRegex(data["opening_id"], r"^[0-9a-f]{16}$")
                    plan = dsc_session._GAMES[(session, number)].lines[profile, chess.WHITE]
                    rows = tuple(plan.rows)
                    self.assertTrue(5 <= len(rows) <= 10)
                    self.assertEqual(data["opening_plies"], len(rows))
                    self.assertEqual(data["opening_id"], dsc_session._digest(
                        "observed-line-v1", *(f"{ply}:{fen}:{uci}" for ply, fen, uci in rows),
                    )[:16])
                    board = chess.Board()
                    for ply, fen, uci in rows:
                        self.assertEqual(board.ply(), ply)
                        self.assertEqual(board.fen().rsplit(" ", 2)[0], fen)
                        self.assertTrue(board.is_legal(chess.Move.from_uci(uci)))
                        board.push_uci(uci)
                    self.assertEqual(data["uci"], rows[0][2])
                    ids.add(data["opening_id"])
                    plans.add(rows)

                    if number == 1:
                        # Changing the per-move seed does not resample the game.
                        retry = self.post_move(client, body | {"seed": 999})
                        requests += 1
                        self.assertEqual((retry["uci"], retry["opening_id"]),
                                         (data["uci"], data["opening_id"]))
                        follow = chess.Board()
                        for _, _, uci in rows[:2]:
                            follow.push_uci(uci)
                        progressed = self.post_move(client, body | {"fen": follow.fen()})
                        requests += 1
                        self.assertEqual((progressed["selector"], progressed["uci"], progressed["opening_id"]),
                                         ("book", rows[2][2], data["opening_id"]))
                with self.subTest(profile=profile):
                    self.assertEqual(len(ids), 2)
                    self.assertEqual(len(ids), len(plans))
            self.assertEqual(len(probe.calls), requests)
