import unittest
import chess
import chess.engine
from research.v6_tactical_dataset.adjudicate import interval,label,regret,search,validate

def pv_cp(x,lo=None,hi=None):
    if lo is None and hi is None: lo=hi=x
    return {'cp':x,'cp_interval':{'lo':lo,'hi':hi}}
def fake(move, regret_pair, losses):
    out={}
    for i,k in enumerate(('low','high')):
        lo,hi=regret_pair[i]
        out[k]={'forced':{move:{'reply':'d7d5','trajectory':{str(j):{'material_delta_cp':v}
                for j,v in zip((2,4,6),losses[i])}}},'regret':{move:{'lo':lo,'hi':hi}}}
    return out

class AdjudicateTests(unittest.TestCase):
    def test_one_sided_regret(self):
        pool={'a':pv_cp(-200,-200,None),'b':pv_cp(20)}
        self.assertEqual(regret(pool,'a'),{'lo':0,'hi':220})
        pool['a']=pv_cp(-200,None,-200)
        self.assertEqual(regret(pool,'a'),{'lo':220,'hi':None})
        pool['a']=pv_cp(25)
        self.assertEqual(regret(pool,'a'),{'lo':0,'hi':0})
        self.assertEqual(interval(30,True,True),(None,None))
    def test_risk_adjudication_and_censoring(self):
        m='e2e4'; loss=[(-300,-300,-300),(-300,-300,-300)]
        v=label(m,fake(m,[(0,10),(0,20)],loss))
        self.assertEqual(v['label'],'viable_material_risk')
        self.assertTrue(v['compensation_h6'])
        self.assertEqual(label(m,fake(m,[(180,None),(160,240)],loss))['label'],'refuted_material_risk')
        v=label(m,fake(m,[(0,20),(180,240)],loss))
        self.assertEqual(v['label'],'uncertain')
        self.assertIn('quality_interval_inconclusive',v['censoring'])
        v=label(m,fake(m,[(0,20),(0,20)],[(-300,-300),(-300,0,0)]))
        self.assertEqual(v['label'],'uncertain')
        self.assertIn('material_disagrees_across_budgets',v['censoring'])
    def test_normalizing_score_pov_flips_the_bound(self):
        class OppositePerspective:
            def analyse(self,b,*args,**kwargs):
                return {'pv':[chess.Move.from_uci('e2e4')],
                        'score':chess.engine.PovScore(chess.engine.Cp(20),chess.BLACK),'lowerbound':True}
        got=search(OppositePerspective(),chess.Board(),1,1,'e2e4')
        self.assertEqual(got['cp_interval'],{'lo':None,'hi':-20})
        self.assertTrue(got['upperbound'])
        self.assertFalse(got['lowerbound'])
    def test_reference_blind_exact_board_replay(self):
        b=chess.Board()
        b.push_uci('e2e4')
        x=dict(id='aligned',game_id='g',split='dev',side='black',ply=1,history=['e2e4'],fen=b.fen(),
               actual='e7e5',alternatives=[{'move':'e7e5','kind':'historical','cheap_loss_cp':100},
               {'move':'c7c5','kind':'attack'}],observed=['not visible'],references={'moves':'not visible'})
        r,replay=validate(x)
        self.assertEqual(replay.fen(),b.fen())
        self.assertEqual(r,validate(x|{'observed':['different'],'references':False})[0])
        self.assertNotIn('cheap_loss_cp',r['alternatives'][0])
        with self.assertRaises(ValueError):validate(x|{'split':'reserve'})

if __name__=='__main__':unittest.main()
