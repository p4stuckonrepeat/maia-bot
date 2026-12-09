"""Hard-negative isolation and strict conjunction checks."""
import unittest
from pathlib import Path
import chess
from research.v6_tactical_dataset.expansion.negatives import (
    blind, classify, guarded, material, opportunity, pressure,
)

class Negatives(unittest.TestCase):
    def test_strict_opportunity_and_reversible_board(self):
        b=chess.Board('3qk3/8/8/8/8/8/8/3QK3 w - - 0 1')
        fen=b.fen()
        move=chess.Move.from_uci('d1d7')
        self.assertIn(move,b.legal_moves)
        offer=opportunity(b,move,pressure(b,b.turn),material(b,b.turn))
        self.assertTrue(offer['check'])
        self.assertGreaterEqual(offer['cheap_loss_cp'],200)
        self.assertEqual(b.fen(),fen)
        option=chess.Move.from_uci('e1f1')
        self.assertIsNone(opportunity(b,option,pressure(b,b.turn),material(b,b.turn)))

    def test_blind_projection_drops_scout_signals(self):
        row={'id':'r','game_id':'g','split':'development','ply':1,'history':['a2a3'],
             'fen':'test','side':'black','actual':'e7e5','tal_loss':True,'exposure':'train'}
        offer={'move':'d7d5','raw_probability':.2,'cheap_loss_cp':200}
        b=blind(row,[offer])
        self.assertNotIn('tal_loss',b)
        self.assertNotIn('exposure',b)
        self.assertEqual(b['alternatives'][1],{'move':'d7d5','kind':'material_offer'})
        for name in ('qualification','reserve','holdout'):
            with self.assertRaises(ValueError): guarded(Path('/tmp')/name)

    def test_refutation_requires_strict_risk_and_viable_actual(self):
        scout={'id':'r','game_id':'g','actual':'a','offers':[{'move':'b','raw_probability':.02}],
               'tal_loss':True,'exposure':'train'}
        refuted={'label':'refuted_material_risk','quality':'refuted','regret':[{'lo':150}],
                 'stable_material_loss_h6':False}
        verdict={'id':'r','game_id':'g','alternatives':{'a':{'quality':'viable','regret':[]},'b':refuted}}
        m,rows=classify([scout],[verdict]);self.assertEqual(m['from_loss_hard_confirmed'],1)
        self.assertEqual(len(rows),1)
        refuted['label']='not_material_risk'
        _,rows=classify([scout],[verdict]);self.assertEqual(rows,[])
        refuted['label']='refuted_material_risk'
        verdict['alternatives']['a']['quality']='uncertain'
        _,rows=classify([scout],[verdict]);self.assertEqual(rows,[])
