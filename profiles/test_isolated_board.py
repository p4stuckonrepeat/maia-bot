"""Regression tests for the standalone server-owned practice board.

Runs in the existing DSC Docker test command. No extra dependency or model.
"""
import os
import unittest
from unittest.mock import patch

import chess
from fastapi import FastAPI
from fastapi.testclient import TestClient

from profiles.isolated_board import (
    Game, PracticeBusy, PracticeGames, PracticeUnavailable,
    RevisionRequest, HumanMoveRequest, mount_practice_board,
)

KEY = {"X-Move-Key": "practice-fixture-only"}


class Clock:
    def __init__(self):
        self.t = 100.0

    def now(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


def reply(board, _rng):
    if board.is_legal(chess.Move.from_uci("e7e5")):
        return chess.Move.from_uci("e7e5")
    return min(board.legal_moves, key=lambda m: m.uci())


class IsolatedBoard(unittest.TestCase):
    def make_client(self, picker=reply):
        app = FastAPI()
        games = mount_practice_board(app, picker)
        self.clock = Clock()
        games.now = self.clock.now
        return TestClient(app), games

    def start(self, client):
        with patch.dict(os.environ, {"MOVE_KEY": KEY["X-Move-Key"]}):
            response = client.post("/practice/api/start", headers=KEY, json={})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_strict_scope_and_standard_start(self):
        client, _ = self.make_client()
        with patch.dict(os.environ, {"MOVE_KEY": KEY["X-Move-Key"]}):
            self.assertEqual(client.post("/practice/api/start", json={}).status_code, 401)
            for data in ({"fen": chess.STARTING_FEN}, {"side": "b"}, {"seed": 1},
                         {"history": []}, {"personality": "tal"}, {"target_elo": 3200}):
                self.assertEqual(client.post("/practice/api/start", headers=KEY, json=data).status_code, 422)
            self.assertEqual(client.post("/practice/api/start",
                headers=KEY | {"Origin": "https://chess.com"}, json={}).status_code, 403)
            self.assertEqual(client.post("/practice/api/start",
                headers=KEY | {"Sec-Fetch-Site": "cross-site"}, json={}).status_code, 403)
            self.assertEqual(client.post("/practice/api/start",
                headers=KEY | {"Content-Type": "application/json"},
                content=b" " * 2048).status_code, 413)
        s = self.start(client)
        self.assertRegex(s["session_id"], r"^[A-Za-z0-9_-]{32}$")
        self.assertEqual(s["board"], {chess.square_name(sq): p.symbol()
                                    for sq,p in chess.Board().piece_map().items()})
        self.assertEqual((s["white_ms"], s["black_ms"], s["turn"], s["revision"]),
                         (60000, 60000, "white", 0))
        self.assertEqual(set(s["legal_moves"]), {m.uci() for m in chess.Board().legal_moves})
        self.assertNotIn("fen", s)
        self.assertNotIn("candidates", s)
        self.assertNotIn("model_scores", s)
        page = client.get("/practice")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Content-Security-Policy", page.headers)
        self.assertNotIn(KEY["X-Move-Key"], page.text)

    def test_machine_hint_follows_one_game_across_two_stores(self):
        # Model the Fly proxy routing rule, not a shared database: any
        # subsequent unpinned request is deliberately routed to Machine B.
        owner, other = "32874100b53d85", "d8917263c32a58"
        clients = {}
        stores = {}
        for machine in (owner, other):
            with patch.dict(os.environ, {"FLY_APP_NAME": "practice-fixture",
                                         "FLY_MACHINE_ID": machine}):
                clients[machine], stores[machine] = self.make_client()
        def send(path, data, headers=None):
            headers = headers or {}
            fallback = owner if path == "start" else other
            machine = headers.get("Fly-Force-Instance-Id", fallback)
            return clients[machine].post("/practice/api/" + path, headers=headers, json=data)

        with patch.dict(os.environ, {"MOVE_KEY": KEY["X-Move-Key"]}):
            self.assertEqual(send("start", {}, {"Fly-Force-Instance-Id": owner}).status_code, 401)
            start = send("start", {}, KEY)
        self.assertEqual(start.status_code, 200, start.text)
        self.assertEqual(start.headers.get("X-Practice-Instance"), owner)
        pin = {"Fly-Force-Instance-Id": start.headers["X-Practice-Instance"]}
        sid = {"session_id": start.json()["session_id"]}
        turn = sid | {"revision": 0, "move": "e2e4"}
        self.assertEqual(send("state", sid).status_code, 404)
        self.assertEqual(send("move", turn).status_code, 404)
        self.assertEqual(len(stores[owner].games[sid["session_id"]].board.move_stack), 0)
        self.assertEqual(len(stores[other].games), 0)
        self.assertEqual(send("state", sid, pin).json()["moves"], [])
        played = send("move", turn, pin)
        self.assertEqual(played.status_code, 200, played.text)
        self.assertEqual(played.json()["moves"], ["e4", "e5"])
        self.assertEqual(send("move", turn, pin).status_code, 409)
        self.assertEqual(send("state", {"session_id": "Z"*32}, pin).status_code, 404)
        self.assertEqual(send("state", sid, pin | {"Origin": "https://chess.com"}).status_code, 403)
        reset = send("reset", sid | {"revision": 1}, pin)
        self.assertEqual(reset.status_code, 200, reset.text)
        self.assertEqual((reset.json()["revision"], reset.json()["moves"]), (2, []))
        self.assertEqual(len(stores[other].games), 0)

    def test_start_routing_metadata_is_validated_or_omitted_locally(self):
        for fly_app, machine, expected in (("", "", 200), ("practice-fixture", "", 503),
                                           ("practice-fixture", "invalid machine", 503)):
            with self.subTest(fly_app=fly_app, machine=machine), patch.dict(
                os.environ, {"FLY_APP_NAME": fly_app, "FLY_MACHINE_ID": machine,
                             "MOVE_KEY": KEY["X-Move-Key"]},
            ):
                client, games = self.make_client()
                start = client.post("/practice/api/start", headers=KEY, json={})
                self.assertEqual(start.status_code, expected, start.text)
                self.assertNotIn("X-Practice-Instance", start.headers)
                self.assertEqual(len(games.games), 1 if expected == 200 else 0)

    def test_bullet_clock_and_pace(self):
        calls = []
        def pick(board, rng, **options):
            calls.append(options)
            self.clock.advance(.125)
            return reply(board, rng), dict(think=.5, pace=.25)

        client, games = self.make_client(pick)
        games.timed = True
        sid = self.start(client)["session_id"]
        with patch("profiles.isolated_board.time.sleep", side_effect=self.clock.advance):
            for revision, move in enumerate(("e2e4", "g1f3")):
                self.clock.advance(1.)
                state = games.move(HumanMoveRequest(session_id=sid, revision=revision, move=move))
                self.assertEqual(state["black_ms"], 60000 - 500 * (revision + 1))
        self.assertEqual(calls, [dict(base=60, clock=60, opponent_clock=59, opp_last=1, pace=None),
                                 dict(base=60, clock=59.5, opponent_clock=58, opp_last=1, pace=.25)])
        games.reset(RevisionRequest(session_id=sid, revision=2))
        self.assertIsNone(games.games[sid].pace)

    def test_fast_consecutive_requests_do_not_bill_admission_to_either_clock(self):
        def pick(board, rng, **options):
            return reply(board, rng), {'think': .1}
        client, games = self.make_client(pick)
        games.timed = True
        sid = self.start(client)['session_id']
        with patch('profiles.isolated_board.time.sleep', side_effect=self.clock.advance):
            for revision, move in enumerate(('e2e4','g1f3')):
                self.clock.advance(.01)
                state = games.move(HumanMoveRequest(session_id=sid, revision=revision, move=move))
                self.assertAlmostEqual(state['black_ms'], 60000-100*(revision+1), delta=1)
                self.assertAlmostEqual(state['white_ms'], 60000-10*(revision+1), delta=1)
        self.assertGreater(self.clock.now(), .45)

    def test_committed_legal_turn_and_stale_request(self):
        client, games = self.make_client()
        s = self.start(client)
        body = {"session_id": s["session_id"], "revision": s["revision"], "move": "e2e4"}
        invalid = body | {"move": "e7e5"}
        self.assertEqual(client.post("/practice/api/move", json=invalid).status_code, 422)
        self.assertEqual(client.post("/practice/api/move", json=body | {"fen": chess.STARTING_FEN}).status_code, 422)
        self.clock.advance(1.0)
        res = client.post("/practice/api/move", json=body)
        self.assertEqual(res.status_code, 200, res.text)
        data = res.json()
        self.assertEqual(data["moves"], ["e4", "e5"])
        self.assertEqual(data["board"]["e4"], "P")
        self.assertEqual(data["board"]["e5"], "p")
        self.assertEqual(data["revision"], 1)
        self.assertEqual(data["white_ms"], 59000)
        self.assertEqual(data["turn"], "white")
        self.assertEqual(client.post("/practice/api/move", json=body).status_code, 409)
        self.assertEqual(len(games.games[s["session_id"]].board.move_stack), 2)
        reset = client.post("/practice/api/reset", json={"session_id":s["session_id"],"revision":1})
        self.assertEqual(reset.status_code, 200)
        self.assertEqual(reset.json()["revision"], 2)
        self.assertEqual(reset.json()["moves"], [])
        self.assertEqual(reset.json()["white_ms"], 60000)

    def test_busy_or_failed_reply_rolls_back(self):
        for error, code in ((PracticeBusy, 429), (PracticeUnavailable, 503)):
            with self.subTest(error=error):
                def faulty(_board, _rng):
                    raise error()
                client, games = self.make_client(faulty)
                s = self.start(client)
                body = {"session_id":s["session_id"],"revision":0,"move":"e2e4"}
                self.clock.advance(1)
                response = client.post("/practice/api/move", json=body)
                self.assertEqual(response.status_code, code)
                game = games.games[s["session_id"]]
                self.assertEqual(game.board.fen(), chess.STARTING_FEN)
                self.assertEqual(game.revision, 0)
                self.assertEqual(game.moves, [])
                games.picker = reply
                self.clock.advance(1)
                self.assertEqual(client.post("/practice/api/move", json=body).status_code, 200)

    def test_authoritative_flag_and_expiration(self):
        client, games = self.make_client()
        s = self.start(client)
        self.clock.advance(61)
        response = client.post("/practice/api/state", json={"session_id":s["session_id"]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["result"], "0-1")
        self.assertEqual(response.json()["white_ms"], 0)
        self.assertEqual(response.json()["legal_moves"], [])
        self.clock.advance(1801)
        self.assertEqual(client.post("/practice/api/state", json={"session_id":s["session_id"]}).status_code, 404)

    @unittest.skipUnless(os.getenv("REAL_DSC") == "1", "Requires pinned DSC model")
    def test_real_model_through_existing_app_practice_board(self):
        from profiles.dsc_native import create_app
        with patch.dict(os.environ, {"MOVE_KEY": KEY["X-Move-Key"],
                                     "DSC_MAIA_PRIOR":"0", "DSC_CP_ENGINE":"",
                                     "DSC_HUMAN_TIMING":"0"}), TestClient(create_app()) as client:
            start = client.post("/practice/api/start", headers=KEY, json={})
            self.assertEqual(start.status_code, 200, start.text)
            sid = start.json()["session_id"]
            move = client.post("/practice/api/move", json={"session_id":sid,"revision":0,"move":"e2e4"})
            self.assertEqual(move.status_code, 200, move.text)
            state = move.json()
            self.assertEqual((state["turn"], len(state["moves"])), ("white",2))
            self.assertEqual(state["board"]["e4"],"P")
            self.assertNotIn("candidates", state)
            self.assertTrue(client.get("/health").json()["ok"])


if __name__ == "__main__":
    unittest.main()
