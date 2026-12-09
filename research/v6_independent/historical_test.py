"""Contract checks for the historical slices; run with python -m ...historical_test."""
import chess
import chess.pgn
from research.v6_independent.historical import TAGS,choose_games,get_rows,inspect,metrics,motif,pred_record,tags
import unittest

class MockNative:
    def raw_probs(self,b):
        ms={m.uci():1.0 for m in b.legal_moves};return {u:p/len(ms) for u,p in ms.items()}
    def weights(self,b):
        ms=sorted(m.uci() for m in b.legal_moves)
        return {u:(1/(i+1) if i<8 else 0) for i,u in enumerate(ms)}

class CheckHistorical(unittest.TestCase):
    def game(self):
        g=chess.pgn.Game(headers={'White':'Tal, M','Black':'Person, O','Result':'1-0','Date':'1970.??.??'})
        n=g
        for u in 'e2e4 e7e5 g1f3 b8c6 f1b5 a7a6 b5a4 g8f6 e1g1 f8e7'.split():
            n=n.add_variation(chess.Move.from_uci(u))
        return g
    def test_alignment_and_book_uplift(self):
        g=self.game(); book={'white':{},'black':{}}
        book['white'][' '.join(chess.STARTING_FEN.split()[:4])]={'e2e4':9,'a2a3':-2,'e2e5':40}
        rows=[]
        for b,m,d in get_rows(g,'toy',True,5):
            before=b.fen();p=pred_record(d,b,m,book,MockNative(),g,True)
            self.assertEqual(b.fen(),before);rows.append(p)
        self.assertEqual(rows[0]['source'],'archive')
        self.assertEqual(rows[0]['policy_book_review'],'e2e4')
        self.assertEqual(rows[0]['policy_no_book'],'a2a3')
        self.assertEqual(metrics(rows)['all']['measures']['archive_uplift_exact']['sum'],1)
        self.assertEqual(metrics(rows)['all']['measures']['policy_no_book_5']['n'],1)
        self.assertEqual(metrics(rows)['out_of_book']['measures']['policy_no_book_5']['n'],0)
        self.assertTrue(all(rows[-1][k] is None for k in TAGS))
    def test_move_pressure_no_board_mutation(self):
        b=chess.Board();m=chess.Move.from_uci('e2e4')
        s=b.fen();motif(b,m,True);self.assertEqual(b.fen(),s)

if __name__=='__main__':unittest.main()
