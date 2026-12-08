import hashlib
import unittest

import chess
import numpy as np

from research.v7_repr_features import frame,game,pawn_measures,targets,TARGET_NAMES

class DenseFeatureTests(unittest.TestCase):
    def test_actor_frame_mirrors_colors_and_physical_ids(self):
        board=chess.Board()
        ids={s:s for s in board.piece_map()}
        b=board.mirror()
        other={chess.square_mirror(s):chess.square_mirror(i) for s,i in ids.items()}
        a=frame(board,True,ids,{},0)
        z=frame(b,False,other,{},0)
        np.testing.assert_array_equal(a[0],z[0])
        np.testing.assert_array_equal(a[1],z[1])

    def test_dense_targets_mask_censoring_and_missing_deficit(self):
        g=np.zeros(24,dtype=np.float32)
        present=(g,g,frozenset())
        y,m=targets(present,[present],2)
        self.assertFalse(m.any())
        y,m=targets(present,[present],1)
        self.assertEqual(len(y),len(TARGET_NAMES))
        self.assertFalse(m[2])
        self.assertFalse(m[-1])
        self.assertTrue(m[0])

    def test_passed_and_isolated_pawn_are_separate(self):
        b=chess.Board("7k/8/8/8/4P3/8/8/K7 w - - 0 1")
        q=pawn_measures(b,True)
        self.assertEqual(q[:2],(1,1))

    def test_suffix_does_not_change_prefix_features(self):
        b=chess.Board(); ms=[]
        # Deterministic legal low-history fixture; do not claim historical authenticity.
        for i in range(56):
            legal=sorted(b.legal_moves,key=lambda m:m.uci())
            if not legal:break
            m=legal[(i*17+3)%len(legal)]
            ms.append(m.uci());b.push(m)
        def obj(m):
            return dict(moves=m,game_id=hashlib.sha256(" ".join(m).encode()).hexdigest(),
                        color="white",year=1972,player="fixture",event_key="test",
                        result="1/2-1/2")
        a=game(obj(ms),128); short=game(obj(ms[:42]),128)
        prior={r["ply"]:r for r in short}
        self.assertTrue(prior)
        for r in a:
            if r["ply"] in prior:
                np.testing.assert_array_equal(r["history"],prior[r["ply"]]["history"])
                np.testing.assert_array_equal(r["history_mask"],prior[r["ply"]]["history_mask"])

if __name__=="__main__":unittest.main()
