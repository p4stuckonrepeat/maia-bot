"""Four-piece tactical filter. The offline audit verifies WDL separately."""
import chess
import pytest

from .extension_play import rook_pawn_escape, adjust


ROOT = '8/8/8/8/8/6k1/R6p/4K3 w - - 0 51'


@pytest.mark.parametrize('mirror', [False, True])
@pytest.mark.parametrize('reverse', [False, True])
def test_queen_check_and_king_capture(mirror, reverse):
    b = chess.Board(ROOT)
    moves = [b.parse_uci(m) for m in ('a2a6', 'a2g2', 'a2a3', 'a2h2', 'e1d2')]
    if mirror:
        b = b.mirror()
        moves = [chess.Move(chess.square_mirror(m.from_square), chess.square_mirror(m.to_square))
                 for m in moves]
    assert all(b.is_legal(m) for m in moves)
    snapshot = b.fen()
    weights = [1., 2., 3., 4., 5.]
    expected = [0., 0., 3., 4., 5.]
    if reverse:
        moves.reverse()
        weights.reverse()
        expected.reverse()
    assert rook_pawn_escape(b, moves, weights) == expected
    assert b.fen() == snapshot and not b.move_stack


def test_no_supported_capture_or_near_claim():
    b = chess.Board(ROOT)
    moves = [b.parse_uci(m) for m in ('a2a6', 'a2h2')]
    assert rook_pawn_escape(b, moves, [1., 0.]) == [1., 0.]
    b.halfmove_clock = 99
    assert rook_pawn_escape(b, moves, [1., 1.]) == [1., 1.]


def test_checking_promotion_can_draw_with_king_on_last_rank():
    b = chess.Board('8/8/8/8/8/8/3p1R2/2k2K2 w - - 0 51')
    moves = [b.parse_uci(m) for m in ('f1g1', 'f2d2')]
    assert rook_pawn_escape(b, moves, [1., 1.]) == [1., 1.]


@pytest.mark.parametrize('name,control,clock', [('tal','rapid',90.), ('hikaru','bullet',3.)])
@pytest.mark.parametrize('extension', [False, True])
def test_full_selector(name, control, clock, extension):
    b = chess.Board(ROOT)
    ms = list(b.legal_moves)
    p = adjust(name, b, ms, [1.] * len(ms), clock, control=control, extension=extension)
    by_move = dict(zip([m.uci() for m in ms], p))
    assert by_move['a2h2'] > 0 and by_move['a2a3'] > 0
    assert by_move['a2g2'] == by_move['a2a6'] == 0
