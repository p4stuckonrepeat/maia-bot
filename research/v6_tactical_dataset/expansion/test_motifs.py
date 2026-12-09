import unittest
import chess
from research.v6_tactical_dataset.expansion.motifs import fixture_seed,pending_recapture,quota,LABELS

class MotifTest(unittest.TestCase):
    def test_quiet_seed_retained_without_claiming_durability(self):
        r=fixture_seed(True,0,1,{4:2,8:1,16:4},False,2,0,{})
        self.assertTrue(r['quiet_seed']);self.assertFalse(r['quiet_strict'])
        r=fixture_seed(True,0,1,{4:2,8:3},False,2,0,{})
        self.assertTrue(r['quiet_strict']);self.assertFalse(r['quiet_long'])
        r=fixture_seed(True,0,1,{4:2,8:3,16:2},False,2,0,{})
        self.assertTrue(r['quiet_long'])
        r=fixture_seed(True,0,2,{4:2,8:3,16:3},False,2,0,{})
        self.assertFalse(r['quiet_strict'])

    def test_defense_requires_two_observed_noncheck_snapshots(self):
        self.assertFalse(fixture_seed(False,0,0,{},True,2,0,{4:(1,False)})['defend_strict'])
        self.assertFalse(fixture_seed(False,0,0,{},False,4,2,{4:(2,False),8:(1,True)})['defend_strict'])
        self.assertTrue(fixture_seed(False,0,0,{},False,4,2,{4:(2,False),8:(1,False)})['defend_strict'])
        self.assertTrue(fixture_seed(False,0,0,{},True,3,1,{4:(3,False),8:(2,False)})['defend_strict'])

    def test_zwischenzug_same_claim_and_immediate_comparator(self):
        # Black captures e4, and White can recapture with Nc3 but
        # first inserts Bb5+ c6 before Nxe4.
        b=chess.Board("rnb1kbnr/ppp1qppp/8/3p4/3PP3/2N5/PPP2PPP/R1BQKBNR b KQkq - 0 3")
        b.push_uci("d5e4")
        moves=[chess.Move.from_uci(u) for u in ("f1b5","c7c6","c3e4")]
        q=b.copy()
        for m in moves:
            self.assertIn(m,q.legal_moves)
            q.push(m)
        x=pending_recapture(b,moves)
        self.assertEqual((x["deferred_square"],x["recapture_ply"]),("e4",3))
        self.assertIn("c3e4",x["immediately_available_recaptures"])
        self.assertIsNone(pending_recapture(b,[chess.Move.from_uci("a2a3")]))

    def test_quota_at_most_one_per_game_per_label(self):
        rows=[{"id":str(i),"game_id":str(i//2),"ply":i,"origin":"test","outcome":"loss",
               "side":True,"evidence":{LABELS[0]:{}}} for i in range(10)]
        x=quota(rows,100,"test")
        self.assertEqual(len(x[LABELS[0]]),5)
        self.assertEqual(len({r['game_id'] for r in x[LABELS[0]]}),5)
        self.assertFalse(x[LABELS[1]])
