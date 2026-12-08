import io
import unittest

import chess.pgn
import torch

from research.v7_causal_history import history_vector, position_rows
from research.v7_causal_candidate import fit_candidate

def game(line):
    return chess.pgn.read_game(io.StringIO('[White "Tal, Mikhail"]\n[Black "Botvinnik, Mikhail"]\n'
        '[Result "1-0"]\n\n'+line+' 1-0'))

class CausalHistoryTests(unittest.TestCase):
    def test_prefix_independent_of_future_line(self):
        a=position_rows(game("1.e4 c5 2.Nf3 d6 3.d4"),0)
        b=position_rows(game("1.e4 c5 2.Nf3 d6 3.Bb5+"),0)
        for (_,legal,x),(_,other,y) in zip(a,b,strict=True):
            self.assertEqual(legal,other)
            self.assertTrue(torch.equal(x["hist"],y["hist"]))
            self.assertTrue(torch.equal(x["f"],y["f"]))
        self.assertNotEqual(a[-1][2]["y"],b[-1][2]["y"])

    def test_old_prefix_visible_and_absent_history_is_bounded(self):
        empty=history_vector([(0.,0.,0.,0,0)])
        self.assertTrue(torch.equal(empty,torch.zeros(27)))
        now=[(0.,0.,0.,0,0)]*17
        older=[(0.,1.,0.,0,0)] + now[1:]
        a,b=map(history_vector,(now,older))
        self.assertTrue(torch.equal(a[:18],b[:18]))
        self.assertFalse(torch.equal(a[18:],b[18:]))
        self.assertEqual(tuple(a[[8,17,26]].tolist()),(1.,1.,1.))

    def test_prediction_not_affected_by_retrospective_tags_or_target(self):
        rows=[x[2] for x in position_rows(game("1.e4 c5 2.Nf3 d6 3.d4 cxd4 4.Nxd4 Nf6"),0)]
        for row in rows:
            row["z"]=torch.zeros(len(row["f"]))
        model=fit_candidate([rows],mode="history",steps=4)
        query=rows[-1]
        updated=dict(query,y=0,quiet=not query["quiet"],deficit=not query["deficit"])
        self.assertTrue(torch.equal(model(query),model(updated)))

if __name__=="__main__":
    unittest.main()
