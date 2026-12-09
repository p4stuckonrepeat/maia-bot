import json
from pathlib import Path
import tempfile
import unittest

import chess

from research.v6_tactical_dataset.expansion.unsound_actual import cheap_exposure,exclusions

class UnsoundActualTests(unittest.TestCase):
    def test_check_can_offer_unprotected_moved_piece(self):
        b=chess.Board('4k3/8/8/8/8/8/4Q3/K7 w - - 0 1')
        old=b.fen();m=b.parse_uci('e2e7')
        loss,responses,check,_=cheap_exposure(b,m)
        self.assertTrue(check)
        self.assertEqual(loss,900)
        self.assertEqual(responses,[(900,'e8e7',None)])
        self.assertEqual(b.fen(),old)
    def test_king_cannot_capture_protected_moved_piece(self):
        b=chess.Board('4k3/8/8/8/8/8/4Q3/K3R3 w - - 0 1')
        old=b.fen();m=b.parse_uci('e2e7')
        loss,replies,check,_=cheap_exposure(b,m)
        self.assertTrue(check)
        self.assertEqual(loss,0)
        self.assertEqual(replies,[])
        self.assertEqual(b.fen(),old)
    def test_prior_identity_and_board_are_both_excluded(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'prior.jsonl'
            p.write_text(json.dumps({'id':'i','game_id':'g','ply':44,'fen':chess.STARTING_FEN})+'\n')
            ids,gameply,boards=exclusions([p])
            self.assertEqual(ids,{'i'})
            self.assertEqual(gameply,{('g',44)})
            self.assertEqual(boards,{' '.join(chess.STARTING_FEN.split()[:4])})

if __name__=='__main__':unittest.main()
