import unittest
import torch

from research.v7_preference_expert import fit_model, rows_grouped, smoke

class PreferenceTest(unittest.TestCase):
    def test_feature_mixture_smoke(self):
        smoke()
    def test_both_player_rows_stay_in_same_game(self):
        groups=[[dict(game=2,player=True)],[dict(game=2,player=False)],[dict(game=3,player=True)]]
        grouped=rows_grouped(groups)
        self.assertEqual(len(grouped),2)
        self.assertEqual({r['player'] for r in grouped[0]},{False,True})
    def test_vetted_pairs_only_when_historical_move_preferred(self):
        r=dict(f=torch.zeros(3,7),action=torch.zeros(3,18),ctx=torch.zeros(8),z=torch.zeros(3),y=1,player=True)
        model=fit_model([[r|{'vetted_pairs':[(1,0,.7)]}]],pair_weight=.1,epochs=1)
        self.assertEqual(model.calibration['vetted_pairs_fit'],1)
        with self.assertRaises(ValueError):
            fit_model([[r|{'vetted_pairs':[(0,1,.7)]}]],pair_weight=.1,epochs=1)

if __name__=='__main__': unittest.main()
