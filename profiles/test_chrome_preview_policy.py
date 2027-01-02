"""Computer-only Chrome opt-in: automatic preview is not a geometry-only move."""
from contextlib import ExitStack
import os, random
from unittest import TestCase
from unittest.mock import patch
import chess
from .players import Players
from .practice_http import PremoveRequest, Request, TARGETS
from .server_plans import build, ahead


def request(b, profile='hiraku', **opts):
    return PremoveRequest(fen=b.fen(),personality=profile,target_elo=TARGETS[profile],side='b' if b.turn else 'w',
                          time_control='bullet' if profile=='hiraku' else 'rapid',instant_book=True,
                          observed_positions=[],extension_policy='chrome-ideas-1',plan_version=5,**opts)


class ChromePreviewPolicy(TestCase):
    def setUp(self):
        stack=ExitStack();self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, {'TOBY_DIR':'fixture'}))
        stack.enter_context(patch('profiles.toby.Toby'))
        self.p=Players(stack)

    def test_idle_uses_existing_sample_not_geometric_max(self):
        for profile in ('tal','hiraku'):
            b=chess.Board('7k/8/8/8/8/8/P7/7K b - - 0 42')
            moves=[chess.Move.from_uci(x) for x in ('a2a4','a2a3')]
            req=request(b,profile,clock_ms=2400,opponent_clock_ms=3100,speculative_endgames=True)
            before=b.fen();rng=random.getstate()
            with patch.object(self.p,'_distribution',return_value=(moves,[.9,.1],0)) as model, \
                    patch('profiles.server_plans._PREVIEW_RANDOM.choices',return_value=moves[1:]), \
                    patch('profiles.server_plans.endgame_queue',side_effect=AssertionError('geometry-only path')):
                hint,play=build(self.p,req,b)
            self.assertEqual(random.getstate(),rng)
            self.assertEqual(b.fen(),before)
            self.assertEqual([hint['kind'],play['kind']],['white','play'])
            self.assertEqual(hint['move'],moves[1].uci())
            after=b.copy();after.push_uci(hint['trigger'])
            self.assertTrue(after.is_legal(moves[1]))
            self.assertIn(after.fen(),play['positions'])
            self.assertEqual(model.call_count,1)
            self.assertTrue(model.call_args.kwargs['speculative'])
            self.assertTrue(model.call_args.kwargs['extension'])
            self.assertEqual(model.call_args.args[0],profile)
            self.assertEqual(model.call_args.kwargs['clock'],2.4)
            self.assertEqual(model.call_args.kwargs['opponent_clock'],3.1)

    def test_busy_or_unavailable_empty_no_inference_queue(self):
        from fastapi import HTTPException
        b=chess.Board('7k/8/8/8/8/8/P7/7K b - - 0 42')
        req=request(b,clock_ms=2000,speculative_endgames=True)
        self.p.bullet.busy.set()
        with patch.object(self.p,'_distribution',side_effect=HTTPException(429,'busy')) as model:
            self.assertEqual(build(self.p,req,b),[])
            model.assert_not_called()
            self.p.bullet.busy.clear()
            self.assertEqual(build(self.p,req,b),[])
            model.assert_called_once()
        # Legacy behavior is unchanged.
        self.p.bullet.busy.set()
        legacy=req.model_copy(update={'extension_policy':None})
        self.assertEqual(build(self.p,legacy,b)[0]['kind'],'red')

    def test_ahead_preserves_positions_no_inference_no_unbacked_hint(self):
        b=chess.Board('7k/8/8/8/8/8/P7/7K w - - 0 42')
        req=Request(fen=b.fen(),personality='tal',target_elo=2720,side='w',time_control='rapid',
                    instant_book=True,observed_positions=[],extension_policy='chrome-ideas-1',
                    plan_ahead=True,preview_clock_ms=2500)
        with patch.object(self.p,'_distribution',side_effect=AssertionError('live-path inference')):
            v=ahead(self.p,req,b,'a2a4')
        after=b.copy();after.push_uci('a2a4')
        self.assertEqual(set(v['positions']),{after.fen(),after.fen(en_passant='fen')})
        self.assertEqual(v['frames'],[])
        self.assertFalse(b.move_stack)

    def test_explicit_queue_and_legacy_identical(self):
        b=chess.Board('7k/8/8/8/8/8/P7/7K b - - 0 42')
        req=request(b,plan_mode='queue',plan_moves=['a2a3','a3a4'])
        legacy=req.model_copy(update={'extension_policy':None})
        self.assertEqual(build(self.p,req,b),build(self.p,legacy,b))
