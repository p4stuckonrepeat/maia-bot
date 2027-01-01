"""Selected practice mode and real clocks are distinct from training features."""
from contextlib import ExitStack
import os
from unittest.mock import patch

import chess
from fastapi import Response
import pytest

from . import extension_intent, extension_play, toby_style
from .players import Players
from .practice_http import Request


def board():
    b = chess.Board()
    for san in ('e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Be3 e5 '
                'Nb3 Be6 f3 Nbd7 Qd2 b5 g4 h6').split():
        b.push_san(san)
    return b


@pytest.mark.parametrize('extension', [False, True])
def test_observed_mode_clock_and_model_fallback(extension):
    b = board()
    with patch.dict(os.environ, {'TOBY_DIR': 'fixture'}), patch('profiles.toby.Toby') as worker, \
            patch('profiles.players.repertoire', return_value=None), ExitStack() as stack:
        players = Players(stack)
        predict = worker.return_value.predict
        move_list = list(b.legal_moves)
        prior = [.30 if m == b.parse_san('Nd5') else .70 if m == b.parse_san('Bg2') else 0. for m in move_list]
        predict.return_value = prior
        with patch.object(toby_style, 'weights', wraps=toby_style.weights) as head, \
                patch.object(extension_play, 'adjust', wraps=extension_play.adjust) as adjust:
            for profile,rating,target in [('tal',2695,2720), ('hiraku',2799,3200)]:
                for control,base,clock,other in [('rapid',900,0.,4.2), ('bullet',60,0.,4.2),
                                                  ('rapid',600,None,None), ('bullet',60,None,0.)]:
                    body=dict(fen=b.fen(),personality=profile,target_elo=target,side='w',
                              time_control=control,instant_book=True,observed_positions=[],
                              extension_policy=extension_intent.VERSION if extension else None,
                              initial_clock_ms=int(base*1000),clock_ms=None if clock is None else int(clock*1000),
                              opponent_clock_ms=None if other is None else int(other*1000))
                    reply=players.reply(Request(**body),b,Response(),'test',control)
                    expected=(extension_play.bullet_clocks(b.ply(),clock,other)
                              if control=='bullet' and base==60 and (profile=='hiraku' or extension) else (clock,other))
                    assert predict.call_args.args[2:]==(base,*expected)
                    assert predict.call_args.kwargs['control']==control
                    assert predict.call_args.kwargs['rating']==rating
                    assert reply['time_control']==control
                    assert head.call_args.args[3]==(expected[0] if profile=='hiraku' and control=='bullet' else None)
                    assert adjust.call_args.args[4]==clock
                    assert adjust.call_args.kwargs['control']==control
                    assert b.is_legal(chess.Move.from_uci(reply['uci']))


@pytest.mark.parametrize('extension', [False, True])
def test_rapid_observed_pressure_changes_selection_without_new_support(extension):
    b=board(); snapshot=b.fen(),list(b.move_stack)
    with patch.dict(os.environ, {'TOBY_DIR': 'fixture'}), patch('profiles.toby.Toby') as worker, \
            patch('profiles.players.repertoire', return_value=None), ExitStack() as stack:
        p=Players(stack)
        moves=list(b.legal_moves); target=b.parse_san('Nd5'); other=b.parse_san('Bg2')
        prior=[.30 if m==target else .70 if m==other else 0. for m in moves]
        worker.return_value.predict.return_value=prior
        for profile in ('tal','hiraku'):
            weights=[]
            for clock in (300.,2.):
                ms,w,_=p._distribution(profile,b,clock=clock,base=600,opponent_clock=clock,
                                        control='rapid',extension=extension)
                assert ms==moves
                assert all(x>0 or y==0 for x,y in zip(prior,w))
                weights.append(w[moves.index(target)]/sum(w))
            assert weights[1]<weights[0]
    assert (b.fen(),list(b.move_stack))==snapshot
