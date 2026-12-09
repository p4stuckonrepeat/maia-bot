"""Optional actual pinned-checkpoint integration, no service startup or routes."""
import ast
import math
import os
from pathlib import Path
import random
import unittest

import chess

from bot.engine import Maia
from bot.style import classical_score, tal_plan_score
from research.v6_independent.model import REPO, load


def original_style():
    config=dict(chess=chess,math=math,random=random,classical_score=classical_score,
                tal_plan_score=tal_plan_score,STYLE_STRENGTH=1.2,AGGRESSION=1.4)
    code=ast.parse((REPO/'tal'/'v6_api.py').read_text())
    body=[n for n in code.body if isinstance(n,ast.FunctionDef) and n.name=='style_pick']
    if len(body)!=1: raise AssertionError('missing original decision rule')
    exec(compile(ast.Module(body=body,type_ignores=[]),'pinned_style_pick','exec'),config)
    return config


@unittest.skipUnless(os.environ.get('TAL_V6_CHECKPOINT'),'provide verified local TAL_V6_CHECKPOINT to run')
class ModelParity(unittest.TestCase):
    def test_pinned_branch_review_and_practice(self):
        official=Maia('maia3-79m',os.environ['TAL_V6_CHECKPOINT'])
        review=load(threads=3,book=False)
        practice=load(threads=3,mode='practice',book=False)
        branch=original_style()
        study=load(threads=3,mode='study',book=False)
        for seq in ('a2a3 h7h6 g2g3 a7a6','g1h3 b8a6 a2a4'):
            b=chess.Board()
            for u in seq.split(): b.push_uci(u)
            _,top,_=official.choose(b,{'elo':2800,'oppo_elo':2600,'temperature':.85,'top_p':.9},candidates=8)
            sv=branch['style_pick']
            self.assertEqual(review(b),sv(b,top,completed_review=True)[0].uci())
            self.assertEqual(set(review.raw_probs(b)),{m.uci() for m in b.legal_moves})
            self.assertAlmostEqual(sum(review.raw_probs(b).values()),1.,delta=1e-6)
            self.assertAlmostEqual(sum(practice.probs(b).values()),1.,delta=1e-6)
            for c in top:
                self.assertAlmostEqual(review.raw_probs(b)[c['move'].uci()],c['policy'],places=8)
            for seed in range(16):
                branch['random']=random.Random(seed)
                self.assertEqual(study(b,rng=random.Random(seed)),sv(b,top)[0].uci())
                branch['random']=random.Random(seed)
                self.assertEqual(practice(b,rng=random.Random(seed)),sv(b,top)[0].uci())
        review.book=True; practice.book=True; study.book=True
        b=chess.Board()
        counts=review._recorded(b)
        self.assertEqual(review(b),min(counts,key=lambda u:(-counts[u],u)))
        self.assertEqual(study(b),max(counts,key=lambda u:(counts[u],u)))
        self.assertEqual(practice(b,rng=random.Random(44)),
                         random.Random(44).choices(list(counts),weights=list(counts.values()))[0])
