import os
from pathlib import Path
import unittest

import chess

from research.v6_independent.tactical import (get_board, rows, zwischenzug,
                                                eval_engine, STOCKFISH_SHA, sha, validate_source)
import chess.engine

class TacticalTest(unittest.TestCase):
    def test_intermediate_requires_different_square_and_future_recapture(self):
        # A legal toy fixture verifies the detector; it is not benchmark evidence.
        b=chess.Board()
        seq=['e2e4','d7d5','e4d5','d8d5','f1b5']
        for u in seq[:-1]: b.push_uci(u)
        candidate=b.parse_uci(seq[-1])
        self.assertFalse(zwischenzug(b,candidate,[candidate]))
        self.assertFalse(zwischenzug(b,b.parse_uci('b1c3'),[b.parse_uci('b1c3')]))
    def test_real_case_reconstructs(self):
        path=Path(os.environ.get('TAL_TACTICAL_AUTH_PGN','/tmp/tal-v6-eval-inputs/historical-test.pgn'))
        if not path.exists(): self.skipTest('authenticated PGN not prepared')
        with self.assertRaises(ValueError): validate_source(path,None)
        self.assertTrue(validate_source(path,path.with_name('historical-test-manifest.json')))
        rr=rows(path)
        self.assertEqual(len(rr),17)
        self.assertEqual(sum(r['historical_intermediate_recapture_proxy'] for r in rr),2)
        self.assertLessEqual(len({r['game_id'] for r in rr}),7)
        for r in rr:
            b=get_board(r)
            self.assertIn(b.parse_uci(r['actual']),b.legal_moves)
            self.assertEqual(len(r['history']),r['ply'])
    def test_evaluator_does_not_change_board(self):
        path=Path(os.environ.get('TAL_TACTICAL_STOCKFISH',''))
        if not path.is_file(): self.skipTest('Stockfish not supplied')
        self.assertEqual(sha(path),STOCKFISH_SHA)
        b=chess.Board();start=b.fen()
        with chess.engine.SimpleEngine.popen_uci(path) as e:
            d=eval_engine(e,b,800,8,'e2e4')
        self.assertEqual(d['pick'],'e2e4')
        self.assertEqual(start,b.fen())

if __name__=='__main__': unittest.main()
