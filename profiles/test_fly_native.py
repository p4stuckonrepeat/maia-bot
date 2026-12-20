import os
import unittest
from unittest.mock import patch

import chess
from fastapi.testclient import TestClient

from .fly_native import create_app
from .history import HISTORY_PLIES, replay_position
from .practice import PracticeProfiles

START = chess.STARTING_FEN
H = {"X-Move-Key": "local-test-only", "Origin": "https://www.chess.com"}
BODY = dict(fen=START, personality="tal", target_elo=2720, side="w",
            pipeline_version="maia_sample_vet", style_version="tuned-v1",
            session_id="1e6515e4-5cf8-41cd-a736-7749077efd2a", session_game_number=1)
ENV = dict(MOVE_KEY="local-test-only", MAIA_NATIVE_THREADS="1")


class ProbePolicy:
    def __init__(self):
        self.calls = []

    def filename(self, profile):
        return {"tal": "tal.half.pt", "hiraku": "hikaru.half.pt"}[profile]

    def logits(self, profile, fen, history=None, *, use_opening_cache=True):
        self.calls.append((profile, fen, history, use_opening_cache))
        return {move: -float(i) for i, move in enumerate(sorted(m.uci() for m in chess.Board(fen).legal_moves))}


def history_body(root_fen, moves):
    board = replay_position(root_fen, moves)
    return BODY | {"fen": board.fen(), "side": "w" if board.turn else "b",
                   "history": {"root_fen": root_fen, "moves": moves}}


class FlyNative(unittest.TestCase):
    def test_refuses_to_start_unconfigured(self):
        with patch.dict(os.environ, MOVE_KEY=""):
            with self.assertRaisesRegex(RuntimeError, "MOVE_KEY"):
                with TestClient(create_app()):
                    pass

    def test_move_and_precompute_share_history_key_and_preserve_transpositions(self):
        first = history_body(START, ["g1f3", "g8f6", "b1c3", "b8c6"])
        second = history_body(START, ["b1c3", "b8c6", "g1f3", "g8f6"])
        self.assertEqual(first["fen"], second["fen"])
        policy = ProbePolicy()
        with patch.dict(os.environ, ENV), TestClient(create_app(PracticeProfiles(policy))) as client:
            self.assertEqual(client.get("/health").json()["history_max_plies"], HISTORY_PLIES)
            policy.calls.clear()
            for body in (first, second):
                pre = client.post("/precompute", headers=H, json=body)
                move = client.post("/move", headers=H, json=body)
                self.assertEqual(pre.status_code, 200, pre.text)
                self.assertEqual(move.status_code, 200, move.text)
                self.assertEqual(pre.json()["history_plies"], 4)
                self.assertEqual(move.json()["history_plies"], 4)
                self.assertEqual(move.json()["search_calls"], 0)
                self.assertIn(chess.Move.from_uci(move.json()["uci"]), chess.Board(body["fen"]).legal_moves)
            self.assertEqual(policy.calls, [
                ("tal", body["fen"], (START, tuple(body["history"]["moves"])), False)
                for body in (first, first, second, second)
            ])
            # Old clients keep working and do not cache under a history-aware key.
            legacy = BODY | {"fen": first["fen"]}
            for route in ("/precompute", "/move"):
                bare = client.post(route, headers=H, json=legacy)
                self.assertEqual(bare.status_code, 200, bare.text)
                self.assertEqual(bare.json()["history_plies"], 0)
                self.assertEqual(policy.calls[-1], ("tal", first["fen"], None, False))

    def test_history_rejects_bad_plies_or_terminal_fen_before_inference(self):
        legal = history_body(START, ["e2e4"])
        final = chess.Board(legal["fen"])
        final.halfmove_clock += 1
        mismatched_counter = final.fen()
        final = chess.Board(legal["fen"])
        final.castling_rights = 0
        mismatched_rights = final.fen()
        malformed = (
            legal | {"fen": START},
            legal | {"fen": mismatched_counter},
            legal | {"fen": mismatched_rights},
            legal | {"fen": " ".join(legal["fen"].split()[:4])},
            legal | {"history": {"root_fen": START, "moves": ["e2e5"]}},
            legal | {"history": {"root_fen": START, "moves": ["0000"]}},
            legal | {"history": {"root_fen": START, "moves": ["e2e4"] * (HISTORY_PLIES + 1)}},
            legal | {"history": {"root_fen": "broken", "moves": []}},
            legal | {"history": {"root_fen": START.split()[0], "moves": ["e2e4"]}},
            legal | {"history": {"root_fen": START, "moves": ["e2e4"], "extra": True}},
        )
        policy = ProbePolicy()
        with patch.dict(os.environ, ENV), TestClient(create_app(PracticeProfiles(policy))) as client:
            policy.calls.clear()
            for route in ("/move", "/precompute"):
                for body in malformed:
                    with self.subTest(route=route, body=body):
                        self.assertEqual(client.post(route, headers=H, json=body).status_code, 422)
            self.assertEqual(policy.calls, [])
            # Standard FEN writers can show an uncapturable EP square (e3 after e2e4).
            # It normalizes to the same legal FEN, but the other fields must match exactly.
            alternate_fen = replay_position(START, ["e2e4"]).fen(en_passant="fen")
            move = client.post("/move", headers=H, json=legal | {"fen": alternate_fen})
            self.assertEqual(move.status_code, 200, move.text)
            self.assertEqual(move.json()["history_plies"], 1)

    @unittest.skipUnless(os.getenv("REAL_MODELS") == "1", "requires packed model weights")
    def test_authenticated_practice_compatible_with_zero_processes(self):
        import profiles.policy  # Torch's imports may initialize helper libraries.
        with patch.dict(os.environ, ENV), \
                patch("subprocess.Popen", side_effect=AssertionError("No subprocess needed")), \
                TestClient(create_app()) as client:
            info = client.get("/health").json()
            self.assertTrue(info["ok"])
            self.assertFalse(info["uses_stockfish"])
            self.assertEqual(set(info["verified_profiles"]), {"tal","hiraku"})
            cors = client.options("/move", headers={
                "Origin":"https://www.chess.com","Access-Control-Request-Method":"POST",
                "Access-Control-Request-Headers":"Content-Type, X-Move-Key"})
            self.assertEqual(cors.status_code,200)
            self.assertEqual(cors.headers["Access-Control-Allow-Origin"],"https://www.chess.com")
            self.assertEqual(client.post("/move", json=BODY).status_code,401)
            self.assertEqual(client.post("/move", headers=H, json=BODY|{"target_elo":3200}).status_code,422)
            self.assertEqual(client.post("/move", headers=H, json=BODY|{"fen":"broken"}).status_code,422)
            self.assertEqual(client.post("/precompute", headers=H, json=BODY).status_code,200)
            for args,name,model in (
                (BODY,"tal","tal.half.pt"),
                (BODY|{"personality":"hiraku","target_elo":3200,"mode":"signature","seed":6},
                 "hiraku","hikaru.half.pt")):
                r=client.post("/move",headers=H,json=args)
                self.assertEqual(r.status_code,200,r.text)
                data=r.json()
                self.assertEqual((data["src"],data["selector"]),("maia","profiles-v2"))
                self.assertEqual((data["personality"],data["model"]),(name,model))
                self.assertEqual(data["backend_selector"],"maia-native-v1")
                self.assertEqual(data["search_calls"],0)
                self.assertIsNone(data["cp"])
                self.assertFalse(data["uses_stockfish"])
                self.assertEqual(r.headers["X-Pipeline"],"maia-native-v1")
                self.assertIn(chess.Move.from_uci(data["uci"]),chess.Board().legal_moves)

            # Exercise non-starting positions absent from startup warmup and the cache.
            line = ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6", "b5a4",
                    "g8f6", "e1g1", "f8e7", "f1e1", "b7b5", "a4b3", "d7d6", "c2c3"]
            midgame_root = replay_position(START, line[:8]).fen()
            opening = history_body(START, line[:2])
            midgame = history_body(midgame_root, line[8:])
            for body in (opening, midgame):
                for profile, target, model in (("tal", 2720, "tal.half.pt"),
                                               ("hiraku", 3200, "hikaru.half.pt")):
                    r = client.post("/move", headers=H, json=body | {
                        "personality": profile, "target_elo": target, "mode": "raw", "seed": 6,
                    })
                    self.assertEqual(r.status_code, 200, r.text)
                    data = r.json()
                    self.assertEqual(data["model"], model)
                    self.assertEqual(data["history_plies"], len(body["history"]["moves"]))
                    self.assertEqual(data["search_calls"], 0)
                    self.assertFalse(data["uses_stockfish"])
                    self.assertIn(chess.Move.from_uci(data["uci"]), chess.Board(body["fen"]).legal_moves)
