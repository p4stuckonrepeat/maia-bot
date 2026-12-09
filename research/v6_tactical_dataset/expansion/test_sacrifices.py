import json
from pathlib import Path
import tempfile
import unittest

import chess

from research.v6_tactical_dataset.expansion.sacrifices import (
    alternative,denials,fen_key,membership,outcome,
)

class SacrificeTests(unittest.TestCase):
    def test_perspective_outcome(self):
        self.assertEqual(outcome('0-1',chess.WHITE),'loss')
        self.assertEqual(outcome('0-1',chess.BLACK),'win')
        self.assertEqual(outcome('1/2-1/2',chess.WHITE),'draw')
        self.assertIsNone(outcome('*',chess.WHITE))
    def test_prespecified_control_real_board(self):
        b=chess.Board()
        actual=chess.Move.from_uci('e2e4')
        alternative1=alternative(b,actual,'fixed')
        self.assertIn(alternative1,b.legal_moves)
        self.assertNotEqual(alternative1,actual)
        self.assertEqual(alternative1,alternative(b,actual,'fixed'))
    def test_membership_and_deny(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            f=root/'blocked.json'
            f.write_text(json.dumps({'development':[{'id':'g1','blocked_plies':[12,25]}]}))
            self.assertEqual(membership(f),{'g1':{12,25}})
            q=root/'denials.jsonl'; q.write_text(json.dumps({'fen':chess.STARTING_FEN})+'\n')
            self.assertEqual(denials([q]),{fen_key(chess.STARTING_FEN)})

if __name__=='__main__':unittest.main()
