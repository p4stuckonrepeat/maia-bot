"""Independent runtime and scope tests for the audited Tal fixed-pool fit."""
from dataclasses import replace
from math import fsum, tanh
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import chess
from fastapi.testclient import TestClient

from profiles import dsc_native
from profiles.dsc_middlegame import (
    profile_config, move_features, tal_conditional_weight, StyleFeatures,
    TAL_CONDITIONAL_FIELDS, TAL_CONDITIONAL_VERSION,
)
from profiles.practice_http import Request
from profiles.test_dsc_middlegame import CaptureWeights, codes
from profiles.test_dsc_native import Probe, ENV, KEY
from tools.style_audit import features

FEN = "r2q2k1/1b1n1ppp/p2p1b2/1p3N2/3Br3/1B5P/PP3PP1/2RQR1K1 w - - 0 22"
BODY = dict(fen=FEN, personality="tal", target_elo=2720, time_control="rapid",
            mode="raw", instant_book=True, pipeline_version="multipv_reweight",
            style_version="tuned-v1", side="w", seed=2026)


def enabled():
    return replace(profile_config("tal"), conditional_enabled=True)


def priors(board):
    order = sorted(m.uci() for m in board.legal_moves)
    # Force genuine compensated offer into first two positions so that the
    # fallback and gate checks are not vacuous.
    if "b3f7" in order:
        order.remove("b3f7")
        order.insert(0,"b3f7")
    return {u: -i*.025 for i,u in enumerate(order)}


def sample(*, active=False, board=None, body=None, cfg=None, **kw):
    board = chess.Board(FEN) if board is None else board
    rng = CaptureWeights()
    opts = dict(profile="tal", log_priors=priors(board), rng=rng, mode="raw",
                effective_k=400, time_control="rapid", style_target=2720,
                value_policy=object(), tal_conditional=active, weights=enabled() if cfg is None else cfg)
    opts.update(kw)
    move, evidence, candidates = dsc_native.choose(board, **opts)
    return (move.uci(), candidates, getattr(rng, "weights", None), evidence)


class ConditionalTalIndependent(unittest.TestCase):
    def assertSame(self, a, b):
        self.assertEqual(a[:3], b[:3])
        self.assertEqual(a[3], b[3])

    def test_feature_oracle_and_native_gift_untouched(self):
        c = enabled()
        for board in (chess.Board(FEN), chess.Board(FEN).mirror(),
                      chess.Board("k7/8/1QK5/8/8/8/8/8 w - - 0 30")):
            moves = tuple(board.legal_moves)
            for i in range(0,len(moves),6):
                d = move_features(board,moves[i:i+6])
                for u,v in d.items():
                    raw = features(board, chess.Move.from_uci(u))
                    vals = raw | {"sustained_pressure":tanh(v.tal_sustained_pressure/4)}
                    delta = 0. if v.tal_material_offer else max(-.35,min(.35,fsum(
                        vals[k] * c.conditional_weights[k] for k in TAL_CONDITIONAL_FIELDS)))
                    if v.unsafe:delta=min(0.,delta)
                    expected = max(-.8,min(.8,v.tal_log_weight+delta))
                    actual = tal_conditional_weight(board,u,v,v.tal_log_weight,c)
                    self.assertAlmostEqual(expected,actual,places=13)
                    if v.tal_material_offer:
                        self.assertEqual(actual,v.tal_log_weight)
                    if v.unsafe:self.assertLessEqual(actual,v.tal_log_weight)
        gift=move_features(chess.Board(FEN),("b3f7",))["b3f7"]
        self.assertGreater(gift.tal_material_offer,0)

    def test_fitted_posterior_changes_but_exact_pool_and_gate_do_not(self):
        with patch.object(dsc_native,"outcome_scores",lambda p,positions,s,c:dict.fromkeys(positions,.65)):
            before=sample()
            after=sample(active=True)
        self.assertEqual(before[1],after[1])
        self.assertNotEqual(before[2],after[2])
        self.assertEqual(before[3].sampling,after[3].sampling)
        self.assertEqual(before[3].outcome_gate,after[3].outcome_gate)
        self.assertEqual(after[3].conditional_style_prior,TAL_CONDITIONAL_VERSION)

    def test_all_unaudited_paths_retain_original_probabilities(self):
        with patch.object(dsc_native,"outcome_scores",lambda p,positions,s,c:dict.fromkeys(positions,.65)):
            for change in (
                dict(style_target=1800),dict(style_target=None),dict(time_control="bullet"),
                dict(mode="signature"),dict(effective_k=80),dict(value_policy=None),
                dict(prior_requested=True),dict(style_enabled=False),dict(scores={}),
                dict(calibrated=("middlegame",80,.7,.1)),
                dict(opening_move="b3f7"),dict(scheduled_move=chess.Move.from_uci("b3f7")),
                dict(profile="hiraku",time_control="bullet",style_target=3200,cfg=profile_config("hiraku")),
                dict(cfg=replace(enabled(),conditional_enabled=False)),
            ):
                with self.subTest(change=change):
                    self.assertSame(sample(**change),sample(active=True,**change))

    def test_busy_or_unavailable_original_gift_gate_bypasses_fit(self):
        # Both outcomes are existing fallback states. No new response errors
        # and no learned tilt should be introduced when original gate fails.
        for fail in ({"busy":True},{"unavailable":True}):
            with patch.object(dsc_native,"gate_bonuses",return_value=fail):
                self.assertSame(sample(),sample(active=True))

    def test_explicit_wire_dispatch_is_only_verified_shape(self):
        def dispatch(body=BODY,**extra):
            opts=dict(legacy_sampling=True,prior_requested=False,active_prior=None)|extra
            return dsc_native.tal_conditional_request(Request(**body),**opts)
        self.assertTrue(dispatch())
        for fields in (
            dict(personality="hiraku",target_elo=3200,time_control="bullet"),
            dict(target_elo=1800),dict(time_control=None),dict(time_control="bullet"),
            dict(mode="signature"),dict(instant_book=False),dict(strength_mode="custom"),
            dict(pipeline_version="maia_sample_vet"),dict(previous_game_result="win"),
            dict(strength_mode="clamped",account_rating=1500),dict(account_rating=2570),
            dict(clock_ms=60000),dict(initial_clock_ms=300000),
            dict(session_id=str(uuid4())),dict(session_game_number=1),
            dict(history=dict(root_fen=FEN,moves=[])),
        ):
            with self.subTest(fields=fields):self.assertFalse(dispatch(BODY|fields))
        self.assertFalse(dispatch(legacy_sampling=False))
        self.assertFalse(dispatch(prior_requested=True))
        self.assertFalse(dispatch(active_prior=object()))

    def test_actual_http_uses_fitted_route_without_accepting_experimental_request_fields(self):
        # A local deterministic stand-in that is recognized as DSCPolicy by
        # create_app; the real model's reserve replay is a separate test.
        class FakeDSC(dsc_native.DSCPolicy):
            def __init__(self):self.rating_inputs=[]
            def predict(self, board, *, time_control, mover_elo=2578):
                self.rating_inputs.append(mover_elo)
                from types import SimpleNamespace
                return SimpleNamespace(log_priors=priors(board),model_id="dsc-23m",
                    history_plies=len(board.move_stack),time_control=time_control)
        self.assertTrue(profile_config("tal").conditional_enabled)
        with patch.dict(os.environ,ENV|{"DSC_HUMAN_TIMING":"0","DSC_MAIA_PRIOR":"0"}), \
             patch.object(dsc_native,"outcome_scores",lambda p,positions,s,c:dict.fromkeys(positions,.65)), \
             TestClient(dsc_native.create_app(FakeDSC())) as client:
            for body,should in (
                (BODY,True),(BODY|{"strength_mode":"custom"},False),
                (BODY|{"strength_mode":"clamped","account_rating":1500},False),
                (BODY|{"time_control":"bullet"},False),
                (BODY|{"personality":"hiraku","target_elo":3200,"time_control":"bullet"},False),
            ):
                response=client.post("/move",headers=KEY,json=body)
                self.assertEqual(response.status_code,200,response.text)
                data=response.json()
                self.assertEqual(bool(data["style_evidence"]["conditional_style_prior"]),should)
                self.assertTrue(chess.Board(FEN).is_legal(chess.Move.from_uci(data["uci"])))
            response=client.post("/move",headers=KEY,json=BODY|{"tal_conditional":True})
            self.assertEqual(response.status_code,422,response.text)
