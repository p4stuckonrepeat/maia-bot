import unittest

import chess
import torch

from research.v7_preference_features import preference_row

class PreferenceFeatureTests(unittest.TestCase):
    def test_mirror_alignment_and_reversibility(self):
        board=chess.Board()
        for u in ("e2e4","c7c5","g1f3","d7d6","d2d4","c5d4"):
            board.push_uci(u)
        original=(board.fen(),list(board.move_stack))
        legal,row=preference_row(board,board.turn)
        mirrored=board.mirror()
        mlegal,mrow=preference_row(mirrored,mirrored.turn)
        self.assertEqual(original,(board.fen(),list(board.move_stack)))
        self.assertEqual((len(legal),18),row["action"].shape)
        for i,u in enumerate(legal):
            old=chess.Move.from_uci(u)
            mirror=chess.Move(chess.square_mirror(old.from_square),chess.square_mirror(old.to_square),promotion=old.promotion)
            j=mlegal.index(mirror.uci())
            self.assertTrue(torch.allclose(row["action"][i],mrow["action"][j],atol=1e-6))
        self.assertTrue(torch.isfinite(row["action"]).all())

if __name__=="__main__":unittest.main()
