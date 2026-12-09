"""Contract tests for cohort separation, historical censoring and paired metrics."""
import json
from pathlib import Path
import tempfile
import unittest
import chess
from research.v6_tactical_dataset import extract,metrics

class ProtocolTest(unittest.TestCase):
    def test_short_recorded_line_is_censored_not_negative(self):
        b=chess.Board()
        seq=[chess.Move.from_uci(u) for u in ['e2e4','e7e5','g1f3']]
        x=extract.trajectory(b,seq,0,0,0)
        self.assertEqual(set(x['horizons']), {'1','2'})
        self.assertEqual(x['right_censored'],[4,8,12,16])
        self.assertEqual(b.fen(),chess.STARTING_FEN)

    def test_strong_holdout_role_guards(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'manifest.json'
            p.write_text(json.dumps({'parts':{'reserve':{'file':'reserve.pgn'}}}))
            with self.assertRaisesRegex(ValueError,'reserve not allowed'):
                list(extract.sources(p))
            p.write_text(json.dumps({'parts':{'development':{'file':'../outside.pgn'}}}))
            with self.assertRaisesRegex(ValueError,'unexpected corpus path'):
                list(extract.sources(p))

    def test_case_dedup_never_reuses_transposed_board(self):
        key=' '.join(chess.STARTING_FEN.split()[:4])
        rows=[{'id':i,'game_id':i,'fen':chess.STARTING_FEN,'tags':['declined_risk']} for i in ('a','b')]
        selected,counts=extract.select(rows,12,set())
        self.assertEqual(len(selected),1)
        self.assertEqual(counts,{'declined_risk':1})
        self.assertEqual(extract.select(rows,12,{key})[0],[])

    def test_alternate_probability_tie_and_cluster_unit(self):
        self.assertEqual(metrics.pair(0.,0.),.5)
        self.assertEqual(metrics.pair(.6,.15),1.)
        s=metrics.paired_stats([{'game_id':'same'}]*5,[(1,0)]*5)
        self.assertEqual(s['games'],1)
        self.assertIsNone(s['styled_minus_raw_game_ci95'])
        self.assertEqual(s['support'],'insufficient')

if __name__=='__main__':unittest.main()
