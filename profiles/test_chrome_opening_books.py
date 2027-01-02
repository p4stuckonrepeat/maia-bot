"""Frozen historical book support and existing computer-only extension routing."""
from contextlib import ExitStack
import os
from unittest import TestCase
from unittest.mock import patch

import chess
from .players import Players, PLAYERS, opening_weights, repertoire, book_key
from . import chrome_hikaru_opening
from .practice_http import PremoveRequest, TARGETS
from .server_plans import build, forecast, compatible, step


class ChromeOpeningBooks(TestCase):
    def setUp(self):
        stack=ExitStack();self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, {'TOBY_DIR':'fixture'}))
        self.worker=stack.enter_context(patch('profiles.toby.Toby'))
        self.p=Players(stack)

    def expected(self, profile, b, moves, previous=None):
        data=self.p.profiles[PLAYERS[profile]]
        if profile=='tal':
            new=repertoire(self.p.chrome_tal,b);old=repertoire(data,b)
            if new is not None and old is not None:
                return old[0],opening_weights(b,moves,new[1],previous)
        else:
            got=chrome_hikaru_opening.choose(data,b,moves,extension=True,previous=previous,
                                            entries=self.p.chrome_hikaru)
            if got is not None and got['source']=='mixed':
                return got['count'],got['weights']
        old=repertoire(data,b)
        return None if old is None else (old[0],opening_weights(b,moves,old[1],previous))

    def test_selected_map_exact_weights_original_metadata_and_scopes(self):
        for profile,mode,base in (('tal','rapid',600),('hiraku','bullet',60)):
            data=self.p.profiles[PLAYERS[profile]]
            self.assertEqual(len(data['book']),829 if profile=='tal' else 2183)
            for first in (None,'e4'):
                b=chess.Board()
                if first:b.push_san(first)
                moves=list(b.legal_moves)
                original=repertoire(data,b);self.assertIsNotNone(original)
                previous=max(original[1],key=original[1].get)
                count,expected=self.expected(profile,b,moves,previous)
                actual,weights,n=self.p._distribution(profile,b,base=base,control=mode,extension=True,previous=previous)
                self.assertEqual((moves,expected,count),(actual,weights,n))
                self.assertEqual(n,original[0])
                self.assertTrue(all(w>0 for w,m in zip(weights,moves) if m.uci() in original[1]))
                old=opening_weights(b,moves,original[1],previous)
                options=[dict(extension=False),dict(extension=True,practice=True),dict(extension=True,control='bullet' if mode=='rapid' else 'rapid'),dict(extension=True,base=base+1),dict(extension=True,increment=1)]
                for option in options:
                    kwargs=dict(base=base,control=mode,previous=previous);kwargs.update(option)
                    self.assertEqual(self.p._distribution(profile,b,**kwargs),(moves,old,original[0]))
        self.worker.return_value.predict.assert_not_called()

    def test_exact_book_refresh_and_recency(self):
        for profile,mode,base in (('tal','rapid',600),('hiraku','bullet',60)):
            b=chess.Board();b.push_san('e4');partial=b.copy(stack=False)
            m=list(b.legal_moves);old=repertoire(self.p.profiles[PLAYERS[profile]],b)
            previous=max(old[1],key=old[1].get)
            without=self.p.opening_selection(profile,b,m,base=base,control=mode,extension=True)
            with_previous=self.p.opening_selection(profile,b,m,base=base,control=mode,extension=True,previous=previous)
            cached=self.p.opening_selection(profile,partial,m,base=base,control=mode,extension=True,previous=previous)
            self.assertEqual(with_previous,cached)
            self.assertEqual(with_previous,self.expected(profile,b,m,previous))
            self.assertEqual([x>0 for x in with_previous[1]],[x>0 for x in without[1]])
            self.assertGreater(with_previous[1][m.index(chess.Move.from_uci(previous))],0)
        self.worker.return_value.predict.assert_not_called()

    def test_conditional_chrome_preview_uses_same_actual_book_weights(self):
        for profile,mode,base in (('tal','rapid',600),('hiraku','bullet',60)):
            b=chess.Board();b.push_san('e4');data=self.p.profiles[PLAYERS[profile]]
            def lookup(turn,legal,previous=None):
                return self.p.opening_selection(profile,turn,legal,base=base,control=mode,extension=True,previous=previous)
            trigger=forecast(b,data,45.,lookup)
            projected=b.copy();projected.push(trigger);legal=list(projected.legal_moves)
            selected=lookup(projected,legal)
            self.assertIsNotNone(selected)
            previous=legal[max(range(len(legal)),key=selected[1].__getitem__)].uci()
            expected=lookup(projected,legal,previous)
            req=PremoveRequest(plan_version=5,personality=profile,target_elo=TARGETS[profile],time_control=mode,
                               side='w',fen=b.fen(),instant_book=True,observed_positions=[chess.STARTING_FEN],
                               extension_policy='chrome-ideas-1',past_openings={book_key(projected):previous})
            with patch('profiles.server_plans._PREVIEW_RANDOM.choices',return_value=[legal[max(range(len(legal)),key=expected[1].__getitem__)]]) as draw:
                frames=build(self.p,req,b)
            self.assertTrue(frames)
            self.assertEqual(draw.call_args.args[0],legal)
            self.assertEqual(draw.call_args.kwargs['weights'],expected[1])
            self.assertEqual(self.p.opening_selection(profile,projected,legal,base=base,control=mode,extension=True,previous=previous),expected)
            self.assertTrue(projected.is_legal(chess.Move.from_uci(frames[0]['move'])))
        self.worker.return_value.predict.assert_not_called()

    def test_red_compatibility_restores_causal_prefix(self):
        b=chess.Board()
        for san in ('e4','e5','Nf3'):
            b.push_san(san)
        t=step(b,b.parse_san('d6'))
        exact=b.copy();exact.push_san('d6')
        # The truncated proof stack misses the first absent own-turn key.
        prefix=chess.Board();prefix.push_san('e4');prefix.push_san('e5')
        data={'book':{book_key(prefix):[2,{'g1f3':1.}],book_key(exact):[2,{'f1b5':1.}]}}
        self.assertIsNone(repertoire(data,exact))
        self.assertIsNotNone(repertoire(data,t))
        move=exact.parse_san('d4')
        self.assertFalse(compatible(data,[t],move,{}))
        seen=[]
        def lookup(turn,legal,previous):
            seen.append(turn.copy());entry=repertoire(data,turn)
            return None if entry is None else (entry[0],opening_weights(turn,legal,entry[1],previous))
        self.assertTrue(compatible(data,[t],move,{},book_lookup=lookup,parent=b))
        self.assertEqual(seen[0].move_stack,exact.move_stack)

    def test_manual_bypasses_candidate_and_offbook_fallback(self):
        b=chess.Board(); req=PremoveRequest(plan_version=5,personality='tal',target_elo=2720,time_control='rapid',side='w',fen=b.fen(),instant_book=True,observed_positions=[],extension_policy='chrome-ideas-1',plan_mode='line',plan_moves=['e2e4','e7e5','g1f3'])
        with patch.object(self.p,'opening_selection',side_effect=AssertionError('manual consulted book')):
            self.assertTrue(build(self.p,req,b))
        b.push_san('e4');b.push_san('f6')
        moves=list(b.legal_moves)
        self.assertIsNone(self.p.opening_selection('tal',b,moves,base=600,control='rapid',extension=True))
