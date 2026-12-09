"""Private quarantine primitive checks, with no historical qualification fixtures."""
import unittest
import chess
from research.v6_tactical_dataset.expansion.corpus import board_hash,board_ids,blocked_plies,weighted_priority

class CorpusQuarantine(unittest.TestCase):
    def test_transposition_and_clocks(self):
        a,b=chess.Board(),chess.Board()
        for u in 'g1f3 g8f6 b1c3 b8c6'.split():a.push_uci(u)
        for u in 'b1c3 b8c6 g1f3 g8f6'.split():b.push_uci(u)
        b.halfmove_clock=42;b.fullmove_number=57
        self.assertEqual(board_hash(a),board_hash(b))
        b.turn=not b.turn
        self.assertNotEqual(board_hash(a),board_hash(b))
    def test_blocked_position_before_each_move_not_terminal(self):
        s='e2e4 e7e5 g1f3'.split()
        keys=list(board_ids(s))
        self.assertEqual(blocked_plies(s,{keys[0],keys[2],keys[3]}),[0,2])
    def test_weighting_is_metadata_only_and_reproducible(self):
        self.assertEqual(weighted_priority('x','win'),weighted_priority('x','draw'))
        self.assertAlmostEqual(weighted_priority('x','loss')*2,weighted_priority('x','win'))
if __name__=='__main__':unittest.main()
