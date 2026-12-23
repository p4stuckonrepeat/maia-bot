"""Pure local regression tests for the audited conditional Tal practice fit."""
from dataclasses import replace
from math import fsum, tanh
import unittest
from unittest.mock import patch
from uuid import uuid4

import chess

from profiles import dsc_native
from profiles.dsc_middlegame import (
    StyleFeatures, TAL_CONDITIONAL_FIELDS, TAL_CONDITIONAL_VERSION,
    move_features, profile_config, tal_conditional_weight,
)
from profiles.practice_http import Request
from profiles.test_dsc_middlegame import CaptureWeights
from tools.style_audit import features

FEN = "4k3/8/2p5/8/8/8/8/3RK3 w - - 0 17"


class TalConditionalPrior(unittest.TestCase):
    def setUp(self):
        self.cfg = replace(profile_config("tal"), conditional_enabled=True)

    def test_numeric_feature_parity_and_terminal_geometry(self):
        # The independent auditor is deliberately not a runtime dependency.
        for board in (chess.Board(FEN), chess.Board(FEN).mirror(),
                      chess.Board("6k1/8/5QK1/8/8/8/8/8 w - - 0 19")):
            roots = list(board.legal_moves)
            for i in range(0,len(roots),6):
                chunk=roots[i:i+6]
                details=move_features(board,chunk)
                for move,detail in ((m,details[m.uci()]) for m in chunk):
                    flags=features(board,move)
                    linear=fsum(self.cfg.conditional_weights[k] *
                                (tanh(detail.tal_sustained_pressure/4) if k=="sustained_pressure" else flags[k])
                                for k in TAL_CONDITIONAL_FIELDS)
                    delta=0. if detail.tal_material_offer else max(-.35,min(.35,linear))
                    if detail.unsafe:
                        delta=min(0.,delta)
                    expected=max(-.8,min(.8,detail.tal_log_weight+delta))
                    self.assertAlmostEqual(tal_conditional_weight(board,move.uci(),detail,
                                          detail.tal_log_weight,self.cfg),expected,places=14)

    def test_native_gift_neutral_and_positive_unsafe_suppressed(self):
        b=chess.Board(FEN)
        x=StyleFeatures(tal_material_offer=1,tal_log_weight=.45)
        self.assertEqual(tal_conditional_weight(b,"d1d2",x,.45,self.cfg),.45)
        # A check has a positive coefficient; explicitly unsafe may not benefit.
        b=chess.Board("6k1/8/5QK1/8/8/8/8/8 w - - 0 19")
        x=StyleFeatures(tal_log_weight=.1,unsafe=True)
        self.assertLessEqual(tal_conditional_weight(b,"f6f8",x,.1,self.cfg),.1)

    def test_only_audited_practice_request(self):
        req=Request(fen=FEN,personality="tal",target_elo=2720,time_control="rapid",
                    instant_book=True)
        def allowed(r,**extra):
            return dsc_native.tal_conditional_request(r,**(
                dict(legacy_sampling=True,prior_requested=False,active_prior=None)|extra))
        self.assertTrue(allowed(req))
        for change in ({"personality":"hiraku"},{"target_elo":1800},{"time_control":"bullet"},
                       {"instant_book":False},{"strength_mode":"custom"},{"mode":"signature"},
                       {"pipeline_version":"maia_sample_vet"},{"previous_game_result":"win"},
                       {"session_id":uuid4()},{"session_game_number":1},{"clock_ms":200000},
                       {"initial_clock_ms":600000},{"account_rating":2700},
                       {"history":dict(root_fen=FEN,moves=[])}):
            with self.subTest(change=change):
                self.assertFalse(allowed(req.model_copy(update=change)))
        for x in (dict(legacy_sampling=False),dict(prior_requested=True),dict(active_prior=object())):
            self.assertFalse(allowed(req,**x))

    def test_selector_same_pool_and_busy_gate_fallback(self):
        board=chess.Board(FEN)
        logp={m.uci(): 0. if m.uci() in ("d1d2","d1d5") else -20.
              for m in board.legal_moves}
        def choose(enabled,gate,**extra):
            rng=CaptureWeights()
            with patch.object(dsc_native,"gate_bonuses",return_value=gate):
                _,ev,pool=dsc_native.choose(board,"tal",logp,rng=rng,
                    **(dict(mode="raw",time_control="rapid",style_target=2720,effective_k=400,
                           weights=self.cfg,tal_conditional=enabled,value_policy=object())|extra))
            return ev,pool,rng.weights
        base=choose(False,{})
        active=choose(True,{})
        self.assertEqual(base[0].sampling,active[0].sampling)
        self.assertEqual(base[1],active[1])
        self.assertEqual(active[0].conditional_style_prior,TAL_CONDITIONAL_VERSION)
        self.assertIsNone(base[0].conditional_style_prior)
        for error in ({"busy":True},{"unavailable":True}):
            old,new=choose(False,error),choose(True,error)
            self.assertEqual(old,new)
        for extra in ({"mode":"signature"},{"style_target":1800},{"time_control":"bullet"},
                      {"effective_k":80},{"prior_requested":True},{"memory":None,"value_policy":None}):
            old,new=choose(False,{},**extra),choose(True,{},**extra)
            self.assertEqual(old,new)

if __name__=="__main__":
    unittest.main()
