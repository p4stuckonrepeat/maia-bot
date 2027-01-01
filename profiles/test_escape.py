"""Final immediate mate defense in offline practice."""
import chess
import pytest
from . import extension_play as play
from .extension_tactics import mating_reply


@pytest.mark.parametrize('name', ['tal', 'hikaru'])
@pytest.mark.parametrize('extension', [True, False])
def test_escape_in_low_weight_tail(name, extension):
    board = chess.Board('7k/1p3R1p/2b3pB/2K2p2/7P/6P1/P7/8 b - - 16 48')
    before = board.fen()
    moves = list(board.legal_moves)
    safe = {'Bd5', 'b6+'}
    for move in moves:
        san = board.san(move)
        board.push(move)
        assert bool(mating_reply(board)) == (san not in safe)
        board.pop()
    for order in [moves, moves[::-1]]:
        weights = [.001 if board.san(m) in safe else 1. for m in order]
        out = play.adjust(name, board, order, weights, 10.,
                          control='bullet' if name == 'hikaru' else 'rapid', extension=extension)
        assert {board.san(m) for m, p in zip(order, out) if p} == safe
        assert board.fen() == before


def test_escape_does_not_invent_support_or_drop_all_moves():
    board = chess.Board('7k/1p3R1p/2b3pB/2K2p2/7P/6P1/P7/8 b - - 16 48')
    moves = [board.parse_san(s) for s in ['Kg8', 'Bd5', 'b6+']]
    weights = [1., 0., 0.]
    assert play.avoid_immediate_loss(board, moves, weights, weights) == weights
    out = play.avoid_immediate_loss(board, moves, [1., 0., .001], weights)
    assert out == pytest.approx([0., 0., 1.])


def test_fringe_loss_does_not_change_relative_odds_of_escapes():
    board = chess.Board('6k1/5ppp/8/8/8/8/3r1PPP/R5K1 w - - 0 33')
    moves = [board.parse_san(s) for s in ('h3', 'g3', 'Ra2')]
    prior = [.7, .299, .001]
    out = play.avoid_immediate_loss(board, moves, prior, prior)
    assert out == pytest.approx([.7 / .999, .299 / .999, 0.])
