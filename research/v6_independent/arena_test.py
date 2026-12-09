"""Small deterministic tests for the independent arena; no weights or network."""
import io
from types import SimpleNamespace
import unittest

import chess

from research.v6_independent.arena import as_legal, fixture, OPENINGS, outcome, play

def fixture_policy():
    return lambda b:min(m.uci() for m in b.legal_moves)

class LocalOpponent:
    def play(self,b,*args,**kwargs):
        return SimpleNamespace(move=max(b.legal_moves,key=lambda m:m.uci()))

class TestArena(unittest.TestCase):
    def test_all_opening_starts_are_distinct_and_legal(self):
        lines=[fixture(o)[1] for o in OPENINGS]
        self.assertEqual(len(set(lines)),6)
        self.assertTrue(all(len(x)==10 for x in lines))

    def test_play_and_cap(self):
        f=io.StringIO()
        rows=play(fixture_policy(),LocalOpponent(),["sicilian_najdorf"],"fixture","local",10,14,f)
        self.assertEqual([(r["result"],r["reason"],r["plies"]) for r in rows],
                         [("*","cap_unfinished",14)]*2)
        self.assertEqual(outcome({r["color"]:r for r in rows})["game_score_bounds"],[0.,1.])
        self.assertEqual(f.getvalue().count('[Result "*"]'),2)

    def test_illegal_move_rejected(self):
        with self.assertRaises(ValueError):as_legal(chess.Board(),"e2e5")
