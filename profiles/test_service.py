import os
import unittest
from unittest.mock import patch

import chess
from fastapi.testclient import TestClient
from profiles import server as api
from profiles.style import attack, distribution, zone, tal_factor


class Service(unittest.TestCase):
    def test_zone(self):
        for piece, weight in zip("QRBN", (18, 12, 7, 7)):
            b = chess.Board(f"4k3/8/4{piece}3/8/8/8/8/K7 b - - 0 1")
            self.assertEqual(zone(b, True), weight)
            self.assertEqual(zone(b.mirror(), False), weight)

    def test_shadow(self):
        b = chess.Board("4k3/8/8/8/8/8/R7/4K3 w - - 0 1")
        self.assertEqual(attack(b, True), 28 + 22)
        self.assertEqual(attack(b, True, True), 28 + 28)

    def test_sac(self):
        b = chess.Board("6k1/5ppp/8/8/8/3B4/8/K7 w - - 0 1")
        pv = [chess.Move.from_uci(m) for m in ("d3h7", "g8h7", "a1b1")]
        self.assertGreater(tal_factor(b, pv, -30, 0, -1, False), 0)
        self.assertEqual(tal_factor(b, pv, -151, 0, -1, False), 0)
        self.assertEqual(tal_factor(b, pv, -30, 0, -5, False), 0)
        self.assertGreater(tal_factor(b, pv, -30, 0, -1, True),
                           tal_factor(b, pv, -30, 0, -1, False))

    def test_all_candidates(self):
        b = chess.Board()
        lines = [([m], -100*i) for i, m in enumerate(list(b.legal_moves)[:5])]
        for p in api.TARGETS:
            dist = distribution(b, lines, {m.uci(): -3 for m in b.legal_moves}, p, "tuned-v1")
            self.assertEqual(len(dist), 5)
            self.assertAlmostEqual(sum(dist.values()), 1)
            self.assertTrue(all(v > 0 for v in dist.values()))

    def test_contract(self):
        body = dict(fen=chess.STARTING_FEN, personality="tal", target_elo=2720)
        with TestClient(api.app) as c, patch.dict(os.environ, MOVE_KEY=""):
            for changes in ({"fen":"bad"}, {"target_elo":3200}, {"style_version":"bad"},
                            {"fen":"7k/6Q1/6K1/8/8/8/8/8 b - - 0 1"}):
                self.assertEqual(c.post("/move", json=body | changes).status_code, 422)
            with patch.object(api, "MODE", "rated-reduced"):
                self.assertEqual(c.post("/move", json=body).status_code, 403)
            with patch.object(api, "MODE", "rated-target"):
                self.assertEqual(c.post("/move", json=body | {"style_version":"astral-v1"}).status_code, 403)
            with patch.dict(os.environ, MOVE_KEY="required"):
                self.assertEqual(c.post("/move", json=body).status_code, 401)

    @unittest.skipUnless(os.getenv("REAL_MODELS"), "set REAL_MODELS=1 for integration")
    def test_real(self):
        with TestClient(api.app) as c, patch.dict(os.environ, PONDER="0", MOVE_KEY=""):
            for p, targets in api.TARGETS.items():
                b = chess.Board()
                b.push_uci("e2e4")
                for target, version in zip(targets, ("tuned-v1", "astral-v1")):
                    body = dict(fen=b.fen(), personality=p, target_elo=target, style_version=version)
                    self.assertEqual(c.post("/precompute", json=body).status_code, 200)
                    r = c.post("/move", json=body)
                    self.assertEqual(r.status_code, 200)
                    self.assertIn(chess.Move.from_uci(r.json()["uci"]), b.legal_moves)
                    self.assertEqual(r.json()["style_version"], version)
                    self.assertEqual(r.json()["personality"], p)
                    self.assertEqual(r.json()["src"], "maia")
                    self.assertTrue(r.json()["timing"]["cache_hit"])
                    self.assertEqual(r.json()["model"], {"tal": "tal.half.pt", "hiraku": "hikaru.half.pt"}[p])
                    # No artificial padding — think_ms is pure compute time.
                    self.assertGreaterEqual(r.json()["think_ms"], 0)
            self.assertGreaterEqual(c.get("/health").json()["cache"]["hits"], 4)

class Vetting(unittest.TestCase):
    def test_limit_and_fallback(self):
        import random
        from profiles.vet import vet
        rng = random.Random(72)
        weights = {"a": .9, "b": .1}
        self.assertEqual(vet(weights, {"a": -21, "b": 0}, 3200, rng), ("b", 1))
        self.assertEqual(vet(weights, {"a": -20, "b": 0}, 3200, rng)[1], 2)
        self.assertEqual(vet(weights, {"a": -31, "b": -30, "outside": 0}, 3200, rng), ("b", 0))
        self.assertEqual(vet(dict.fromkeys(range(40), 1.), dict.fromkeys(range(40), 0), 2720, rng)[1], 20)

    def test_compare(self):
        from profiles.calibrate import compare, PIPELINES, TARGETS
        rows = [dict(target=t, pipeline=p, opening_id=str(i), anchor_id="test", clock="test",
                     pool="test", anchor_elo=t, white=i%2, black=i%2)
                for t in TARGETS for p in PIPELINES for i in range(100)]
        result = compare(rows)
        self.assertEqual(len(result), 4)
        self.assertTrue(all(r["error"] == 0 and not r["within_50"] for r in result))
        with self.assertRaises(ValueError):
            compare(rows[:-1])

    @unittest.skipUnless(os.getenv("REAL_MODELS"), "set REAL_MODELS=1 for integration")
    def test_demo_vet(self):
        with patch.dict(os.environ, PONDER="1", MOVE_KEY="demo-test"), TestClient(api.app) as c:
            self.assertEqual(c.get("/health").json()["posture"], "demo")
            for p, targets in api.TARGETS.items():
                for target in targets:
                    body = dict(fen=chess.STARTING_FEN, personality=p, target_elo=target,
                                pipeline_version="maia_sample_vet")
                    h = {"X-Move-Key": "demo-test"}
                    self.assertEqual(c.post("/precompute", json=body, headers=h).status_code, 200)
                    r = c.post("/move", json=body, headers=h)
                    self.assertEqual(r.status_code, 200)
                    self.assertEqual(r.headers["X-Pipeline"], "maia_sample_vet")
                    self.assertIn(chess.Move.from_uci(r.json()["uci"]), chess.Board().legal_moves)
                    self.assertEqual(int(r.headers["X-K-Cp"]), api.K_CP[target])
                    if int(r.headers["X-Survivors"]):
                        self.assertLessEqual(int(r.headers["X-Delta-Cp"]), api.K_CP[target])

class Bullet(unittest.TestCase):
    def test_quality_gate(self):
        lines = [([chess.Move.from_uci(u)], cp) for u, cp in
                 [('e2e4', 40), ('d2d4', 15), ('g1f3', -250)]]
        self.assertEqual(api.candidates(lines, 2720), lines[:2])
        self.assertEqual(api.candidates(lines, 3200), lines[:1])
        mate = [(lines[0][0], 99999), (lines[1][0], 99997)]
        self.assertEqual(api.candidates(mate, 2720), mate[:1])

    def test_preflight(self):
        with TestClient(api.app) as c:
            r = c.options('/move', headers={'Origin': 'https://www.chess.com',
                          'Access-Control-Request-Method': 'POST',
                          'Access-Control-Request-Headers': 'content-type,x-move-key'})
            self.assertEqual(r.status_code, 200)
            self.assertIn("access-control-allow-origin", r.headers)
