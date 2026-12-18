import os
import unittest
from unittest.mock import patch

import chess
from fastapi.testclient import TestClient

from .fly_native import create_app

START = chess.STARTING_FEN
H = {"X-Move-Key": "local-test-only", "Origin": "https://www.chess.com"}
BODY = dict(fen=START, personality="tal", target_elo=2720, side="w",
            pipeline_version="maia_sample_vet", style_version="tuned-v1",
            session_id="1e6515e4-5cf8-41cd-a736-7749077efd2a", session_game_number=1)
ENV = dict(MOVE_KEY="local-test-only", MAIA_NATIVE_THREADS="1")


class FlyNative(unittest.TestCase):
    def test_refuses_to_start_unconfigured(self):
        with patch.dict(os.environ, MOVE_KEY=""):
            with self.assertRaisesRegex(RuntimeError, "MOVE_KEY"):
                with TestClient(create_app()):
                    pass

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
