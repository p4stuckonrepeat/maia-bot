"""V13 preserves v12 preferences and adds cooperative request cancellation."""
from tal.v12_policy import Tal12,TalSearch12
from tal.v11_policy import PROFILES
from tal.v10_policy import BudgetReached
class TalSearch13(TalSearch12):
 cancel_check=None
 def weights(self,board):
  self.trace_prefix=tuple(board.move_stack);self.trace_leaves=[];self.trace_priors={}
  p=super().weights(board)
  chosen=min(p,key=lambda u:(-p[u],u))
  plans=[{**x,'opponent_probability':self.trace_priors.get(chosen,{}).get(x['opponent'],0.)} for x in self.trace_leaves if x['after_move']==chosen]
  self.last_stats['continuations']=sorted(plans,key=lambda x:(-x['opponent_probability'],x['opponent']))[:3]
  self.last_stats['candidates']=[{'uci':u,'probability':float(p[u])} for u in sorted(p,key=lambda u:(-p[u],u)) if p[u]>0][:3]
  return p
 def predict(self,boards):
  if self.cancel_check and self.cancel_check():raise BudgetReached('cancelled')
  result=super().predict(boards)
  if self.cancel_check and self.cancel_check():raise BudgetReached('cancelled')
  prefix=getattr(self,'trace_prefix',None)
  if prefix is not None:
   for b,pred in zip(boards,result):
    if pred is None or tuple(b.move_stack[:len(prefix)])!=prefix:continue
    suffix=b.move_stack[len(prefix):]
    if len(suffix)==1:self.trace_priors[suffix[0].uci()]={u:float(v) for u,v in pred.moves.items()}
    if len(suffix)==2:
     u=min(pred.moves,key=lambda u:(-pred.moves[u],u))
     self.trace_leaves.append({'after_move':suffix[0].uci(),'opponent':suffix[1].uci(),'reply':u,'fen':b.fen(),'kind':'native_leaf_preview'})
  return result
class Tal13(Tal12):
 def __init__(self,ref,style=None,book=None):
  super().__init__(ref,style,book)
  self.policies={m:TalSearch13(ref,self.style,m) for m in PROFILES}
 def select(self,board,mode='rapid',seed=None):
  u=super().select(board,mode,seed);self.last_source=self.last_source.replace('TAL12','TAL13').replace('TAL11','TAL13');return u
 def select_clocked(self,board,mode,seed,clock):
  u=super().select_clocked(board,mode,seed,clock)
  if mode=='blitz' and self.last_source.endswith('CLOCK_EMERGENCY'):raise BudgetReached('insufficient clock for reliable Blitz inference')
  self.last_source=self.last_source.replace('TAL12','TAL13').replace('TAL11','TAL13');return u
