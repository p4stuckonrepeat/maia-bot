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
                    self.assertGreaterEqual(r.json()["think_ms"], api.WINDOW[p][0])
            self.assertGreaterEqual(c.get("/health").json()["cache"]["hits"], 4)
