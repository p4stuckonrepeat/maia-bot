"""Experimental Tal v12: preserve v11 preferences except fully proved wins.

No new neural weights, material bonuses, randomness or external chess engine.
"""
import time
import chess
from tal.v11_policy import Tal11, TalSearch11, PROFILES
from tal.v11_tactics import Budget, ProofBudget, pushed, mate_two_after


def forcing_repair(board, probabilities, *, nodes=384, seconds=.015,
                   roots=6, min_relative_prior=.02):
    """Check plausible checking moves; incomplete branches never change policy."""
    before=dict(probabilities)
    best=max(before.values())
    pool=sorted((u for u,p in before.items() if p>0 and p>=best*min_relative_prior
                 and board.gives_check(chess.Move.from_uci(u))),key=lambda u:(-before[u],u))[:roots]
    budget=Budget(nodes,seconds)
    wins={};stopped=False
    try:
        for u in pool:
            budget.step()
            child=pushed(board,chess.Move.from_uci(u))
            if child.is_checkmate():
                wins[u]=[]
            else:
                proof=mate_two_after(child,budget)
                if proof is not None:wins[u]=proof
    except ProofBudget:
        stopped=True
    if wins:
        chosen=min(wins,key=lambda u:(-before[u],u))
        after={u:float(u==chosen) for u in before}
    else:after=before
    return after,{'proven_wins':wins,'checked_roots':pool,'nodes':budget.visited,
                 'budget_stop':stopped,'changed_move':min(after,key=lambda u:(-after[u],u))!=min(before,key=lambda u:(-before[u],u)),
                 'limits':'Only complete mate-in-one/two proofs override existing preferences.'}


class TalSearch12(TalSearch11):
    def weights(self,board):
        p=super().weights(board)
        stats={'skipped':True,'reason':'no spare budget or baseline already proves a win'}
        start=time.monotonic()
        remaining=self.deadline-start
        existing=self.last_stats.get('tactical_proofs',{})
        if self.mode!='bullet' and remaining>.002 and not existing.get('proven_mates') and self.last_stats.get('fast_path') not in ('forced','mate_in_one'):
            p,stats=forcing_repair(board,p,seconds=min(.015,remaining))
        self.last_stats['v12_forcing_repair']=stats
        self.last_stats['elapsed_ms']=self.last_stats.get('elapsed_ms',0.)+1000*(time.monotonic()-start)
        return p


class Tal12(Tal11):
    def __init__(self,ref,style=None,book=None):
        super().__init__(ref,style,book)
        self.policies={m:TalSearch12(ref,self.style,m) for m in PROFILES}

    def select(self,board,mode='rapid',seed=None):
        u=super().select(board,mode,seed)
        self.last_source=self.last_source.replace('TAL11','TAL12')
        if self.last_stats.get('v12_forcing_repair',{}).get('changed_move'):
            self.last_source='TAL12_PROVEN_ATTACK'
        return u
