"""V13 preserves v12 preferences and adds cooperative request cancellation."""
from tal.v12_policy import Tal12,TalSearch12
from tal.v11_policy import PROFILES
from tal.v10_policy import BudgetReached
class TalSearch13(TalSearch12):
 cancel_check=None
 def weights(self,board):
  p=super().weights(board)
  self.last_stats['candidates']=[{'uci':u,'probability':float(p[u])} for u in sorted(p,key=lambda u:(-p[u],u)) if p[u]>0][:3]
  return p
 def predict(self,boards):
  if self.cancel_check and self.cancel_check():raise BudgetReached('cancelled')
  result=super().predict(boards)
  if self.cancel_check and self.cancel_check():raise BudgetReached('cancelled')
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
