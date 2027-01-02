"""Four-piece finishes against a lone king, with no runtime tablebase."""
import chess
import pytest

from .extension_play import adjust, finishes


PROMOTION = '8/7P/8/3K4/8/8/1R6/k7 w - - 0 51'


@pytest.mark.parametrize('name', ['tal', 'hikaru'])
@pytest.mark.parametrize('control,clock', [('rapid', 90.), ('bullet', 3.)])
@pytest.mark.parametrize('extension', [False, True])
@pytest.mark.parametrize('mirror', [False, True])
def test_promotion_stalemate(name, control, clock, extension, mirror):
    b = chess.Board(PROMOTION)
    if mirror:
        b = b.mirror()
    ms = list(b.legal_moves)
    before = b.fen()
    weights = adjust(name, b, ms, [.999 if m.promotion == chess.QUEEN else .00001 for m in ms],
                     clock, control=control, extension=extension)
    by_piece = {m.promotion: w for m, w in zip(ms, weights) if m.promotion}
    assert by_piece[chess.QUEEN] == by_piece[chess.BISHOP] == by_piece[chess.KNIGHT] == 0
    assert by_piece[chess.ROOK] > 0
    assert b.fen() == before and not b.move_stack


def test_only_major_can_be_taken():
    b = chess.Board('7B/2k5/8/8/8/1R6/K7/8 w - - 0 51')
    moves = [b.parse_uci(m) for m in ('b3b7', 'b3b4', 'b3b5')]
    out, _ = finishes(b, moves, [.8, .15, .05], 3, conversion=True)
    assert out == [0., .15, .05]


def test_no_supported_alternative():
    b = chess.Board(PROMOTION)
    moves = [b.parse_uci(m) for m in ('h7h8q', 'h7h8r')]
    out, _ = finishes(b, moves, [1., 0.], 3, conversion=True)
    assert out == [1., 0.]


def test_spare_pawn_or_rook_can_win():
    b = chess.Board(PROMOTION)
    # After Ra2+ Kxa2 the h-pawn still wins. After h8=R Kxb2 a rook remains.
    moves = [b.parse_uci(m) for m in ('b2a2', 'h7h8r')]
    out, _ = finishes(b, moves, [.6, .4], 3, conversion=True)
    assert out == [.6, .4]


def test_ordinary_stalemate():
    b = chess.Board('8/8/8/8/2R4K/8/1R6/k7 w - - 0 51')
    moves = [b.parse_uci(m) for m in ('c4b4', 'c4c5')]
    out, _ = finishes(b, moves, [.8, .2], None, conversion=True)
    assert out == [0., .2]
