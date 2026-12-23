"""Public practice-route and sampler regression tests (no weights download).

The fixed numerical ratios below were captured at feb87efe on this exact
two-root FEN. They guard *unchanged* non-target behaviour, not model quality.
"""
from dataclasses import replace
from math import isfinite, log1p
import os
import unittest
from unittest.mock import patch

import chess
from fastapi.testclient import TestClient

from profiles import dsc_native
from profiles.dsc_middlegame import StyleFeatures, move_features, profile_config, style_score
from tools.style_audit import features
from profiles.test_dsc_middlegame import CaptureWeights
from profiles.test_dsc_native import Probe, ENV, KEY

FEN = "4k3/8/2p5/8/8/8/8/3RK3 w - - 0 17"
QUIET = "d1d2"
OFFER = "d1d5"  # the pawn on c6 geometrically attacks the moved rook on d5
LEGACY_RATIO = {"hiraku": 0.394496812483221, "tal": 1.0}


def sample(profile, control, target=None, **extra):
    board = chess.Board(FEN)
    priors = {m.uci(): 0. if m.uci() in (OFFER, QUIET) else -20.
              for m in board.legal_moves}
    weights = CaptureWeights()
    kw = dict(style_target=target) if target is not None else {}
    uci, evidence, pool = dsc_native.choose(
        board, profile, priors, rng=weights, mode="raw", time_control=control,
        effective_k=400, **kw, **extra)
    return uci.uci(), evidence, pool, getattr(weights, "weights", None)


class FixedProfileTargets(unittest.TestCase):
    def test_out_of_scope_pairs_retain_baseline_odds_and_candidates(self):
        for profile, control, target in (
            ("hiraku", "rapid", 3200), ("hiraku", "bullet", 2720),
            ("hiraku", "bullet", 1650), ("tal", "bullet", 2720),
            ("tal", "rapid", 3200), ("tal", "rapid", 1800),
            ("tal", "rapid", None), ("hiraku", "bullet", None),
        ):
            with self.subTest(profile=profile, control=control, target=target):
                _, _, pool, w = sample(profile, control, target)
                self.assertEqual(set(pool), {OFFER, QUIET})
                self.assertAlmostEqual(w[OFFER] / w[QUIET], LEGACY_RATIO[profile], places=12)

    def test_offer_definition_uses_archive_geometry_not_compensated_sacrifice(self):
        for board in (chess.Board(FEN), chess.Board(FEN).mirror()):
            moves = tuple(board.legal_moves)
            active, pre = board.fen(), board.copy(stack=False)
            for i in range(0, len(moves), 6):
                batch = moves[i:i + 6]
                observed = move_features(board, batch)
                for move in batch:
                    self.assertEqual(observed[move.uci()].geometric_offer, features(board, move)["offer"])
            self.assertEqual(board.fen(), active)
            pre.fullmove_number = 8
            for i in range(0, len(moves), 6):
                self.assertFalse(any(f.geometric_offer for f in move_features(pre, moves[i:i + 6]).values()))
        detail = move_features(chess.Board(FEN), (OFFER, QUIET))[OFFER]
        self.assertTrue(detail.geometric_offer)
        self.assertEqual(detail.tal_material_offer, 0)

    def test_same_fen_counterfactual_changes_only_matching_profile_and_target(self):
        # Deliberately perturb the one scalar independent of the production fit,
        # so a legitimately retained zero in one profile cannot mask broken wiring.
        for profile, control, target in (("hiraku", "bullet", 3200), ("tal", "rapid", 2720)):
            base = profile_config(profile)
            old = replace(base, offer_tilt=0.)
            tilt = replace(base, offer_tilt=-.18)
            baseline = sample(profile, control, target, weights=old)[3]
            altered = sample(profile, control, target, weights=tilt)[3]
            self.assertLess(altered[OFFER] / altered[QUIET], baseline[OFFER] / baseline[QUIET])
            other_control = "rapid" if control == "bullet" else "bullet"
            for c, t in ((other_control, target), (control, 1800)):
                self.assertEqual(sample(profile, c, t, weights=old)[3],
                                 sample(profile, c, t, weights=tilt)[3])
            other = "tal" if profile == "hiraku" else "hiraku"
            with self.assertRaises(ValueError):
                style_score(other, move_features(chess.Board(FEN), (OFFER,))[OFFER],
                            target=target, control=control, weights=tilt)

    def test_nondefault_motif_weights_read_from_each_profile_only_at_its_target(self):
        # No geometric offer in this fixture: exercise the base weight vector,
        # not just the previously tested scalar concession correction.
        detail = StyleFeatures(tal_sustained_pressure=2, hikaru_king_zone=9)
        for profile, key, new, expected in (("tal", "initiative_gain", .025, log1p(.05)),
                                            ("hiraku", "king_zone_divisor", 100., .09)):
            cfg = profile_config(profile)
            candidate = replace(cfg, weights=dict(cfg.weights) | {key: new})
            legacy = detail.tal_log_weight if profile == "tal" else detail.hiraku_log_weight
            self.assertNotAlmostEqual(legacy, expected)
            self.assertAlmostEqual(style_score(profile, detail, weights=candidate,
                target=cfg.target, control=cfg.control), expected)
            self.assertAlmostEqual(style_score(profile, detail, weights=candidate,
                target=1800, control=cfg.control), legacy)
            with self.assertRaises(ValueError):
                style_score("hiraku" if profile == "tal" else "tal", detail, weights=candidate)

    def test_targeting_does_not_change_pool_or_band(self):
        for profile, control, target in (("hiraku", "bullet", 3200), ("tal", "rapid", 2720)):
            with self.subTest(profile=profile):
                _, baseline, old_pool, _ = sample(profile, control)
                _, styled, new_pool, weights = sample(profile, control, target)
                self.assertEqual(styled.sampling, baseline.sampling)
                self.assertEqual(old_pool, new_pool)
                self.assertTrue(all(isfinite(w) and w > 0 for w in weights.values()))

    def test_style_does_not_override_book_or_scheduled_error(self):
        for profile, control, target in (("hiraku", "bullet", 3200), ("tal", "rapid", 2720)):
            for extra in ({"scheduled_move": chess.Move.from_uci(OFFER)}, {"opening_move": OFFER}):
                with self.subTest(profile=profile, override=extra):
                    with patch.object(dsc_native, "move_features", side_effect=AssertionError):
                        chosen, ev, _, _ = sample(profile, control, target, **extra)
                    self.assertEqual(chosen, OFFER)
                    self.assertIn(ev.style_source, ("session-book", "scheduled-error"))

    def test_actual_userscript_body_reaches_target_without_a_session(self):
        # hiraku.user.js moveBody: no strength_mode, session ID, or session number.
        env = ENV | {"DSC_HUMAN_TIMING": "0", "DSC_MAIA_PRIOR": "0"}
        for profile, target, control in (("hiraku", 3200, "bullet"), ("tal", 2720, "rapid")):
            with self.subTest(profile=profile):
                probe = Probe()
                with patch.dict(os.environ, env), TestClient(dsc_native.create_app(probe)) as client:
                    body = dict(fen=FEN, personality=profile, instant_book=True,
                                time_control=control, target_elo=target,
                                pipeline_version="multipv_reweight", style_version="tuned-v1", side="w")
                    with patch.object(dsc_native, "choose", wraps=dsc_native.choose) as spy:
                        res = client.post("/move", headers=KEY, json=body)
                        self.assertEqual(res.status_code, 200, res.text)
                        self.assertEqual(spy.call_count, 1)
                        self.assertEqual(spy.call_args.kwargs["style_target"], target)
                        self.assertEqual(spy.call_args.kwargs["time_control"], control)
                        data = res.json()
                        self.assertEqual(data["backend_selector"], "chessds-dsc-v1")
                        self.assertEqual(data["effective_target"], target)
                        self.assertTrue(data["legacy_sampling"])
                        self.assertEqual(data["sampling_k"], 400)
                        self.assertEqual(data["history_plies"], 0)
                        self.assertEqual(probe.rating_inputs[-1], 2578)
                        self.assertIn(data["uci"], data["candidates"])

                    with patch.object(dsc_native, "choose", wraps=dsc_native.choose) as spy:
                        res = client.post("/move", headers=KEY, json=body | {
                            "account_rating": 1500, "strength_mode": "clamped"})
                        self.assertEqual(res.status_code, 200, res.text)
                        self.assertEqual(res.json()["effective_target"], 1650)
                        self.assertIn(spy.call_args.kwargs["style_target"], (None, 1650))
