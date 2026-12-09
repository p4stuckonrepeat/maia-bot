import chess
from research.v6_failure_audit import mate_within_two, verify_certificate, after

def test_forced_mating_certificate():
    b=chess.Board("7k/8/5K2/8/6Q1/8/8/8 w - - 0 1")
    before=b.fen()
    c=mate_within_two(b)
    assert c is not None
    verify_certificate(b,c)
    assert b.fen()==before and not b.move_stack

def test_refutation_and_escape():
    b=chess.Board()
    b.push_san("f3")
    b.push_san("e5")
    child=after(b,"g2g4")
    c=mate_within_two(child)
    assert c["move"]=="d8h4" and c["distance"]==1
    verify_certificate(child,c)
    assert mate_within_two(after(b,"g2g3")) is None

def test_terminal_draw_has_no_certificate():
    b=chess.Board("7k/8/8/8/8/8/8/K7 w - - 0 1")
    assert mate_within_two(b) is None
