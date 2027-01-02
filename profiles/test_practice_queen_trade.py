"""Legal middlegame continuations for the isolated practice opponent."""
import chess

from .extension_play import exposed_after_queen_trade


def position(bishop):
    b = chess.Board()
    for san in ('e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Be3 e5 Nb3 Be6 f3 Be7 '
                'Qd2 O-O O-O-O Nbd7 g4 b5 g5 b4 gxf6 bxc3 Qxc3 Nxf6 Na5 Rc8 '
                'Nc6 Qd7 Nxe7+ Qxe7 Qa5 Rc6 Rg1 Rfc8 Rd2 d5 Kb1 dxe4 '
                f'{bishop} exf3 Bxa6 Re8 Qb5').split():
        b.push_san(san)
    return b


def test_queen_trade_uncovers_pinned_defender():
    b = position('Bg5')
    before = b.fen(), list(b.move_stack)
    assert exposed_after_queen_trade(b, b.parse_san('Qc5'))
    assert not exposed_after_queen_trade(b, b.parse_san('Qa7'))
    assert (b.fen(), b.move_stack) == before
    for san in ('Qc5', 'Qxc5', 'Rxc5', 'Bxf6'):
        b.push_san(san)
    assert b.is_pinned(chess.BLACK, chess.G7)
    assert not b.is_legal(chess.Move.from_uci('g7f6'))


def test_legal_bishop_detour_removes_the_threat():
    b = position('Bh6')
    assert not exposed_after_queen_trade(b, b.parse_san('Qc5'))


def test_only_remove_added_practice_credit():
    from .extension_play import adjust

    b = position('Bg5')
    moves = [b.parse_san(m) for m in ('Qa7', 'Qc5')]
    weights = [.84, .16]
    normal = adjust('hikaru', b, moves, weights, 30.)
    practice = adjust('hikaru', b, moves, weights, 30., practice=True)
    assert normal[1] > weights[1]
    assert abs(practice[1] - weights[1]) < 1e-12
    assert abs(sum(practice) - sum(normal)) < 1e-12
    assert (adjust('tal', b, moves, weights, None, practice=True)
            == adjust('tal', b, moves, weights, None))
