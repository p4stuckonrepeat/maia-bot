"""Replay completed proofs, then check changed opportunities against full v11."""
import json,time
import chess
from research.v12.evaluate_policy import ROOT,CHECKPOINT
from research.v6_independent.foundation_loader import load
from research.v11.benchmark import replay
from tal.v11_policy import TalSearch11
from tal.v12_policy import forcing_repair
from tal.v11_tactics import pushed

def main():
 rows=[json.loads(s) for s in (ROOT/'attack-screen.jsonl').read_text().splitlines()]
 for r in rows:
  b=replay(r)
  for u,branches in r['proof']['proven_wins'].items():
   child=pushed(b,chess.Move.from_uci(u))
   if branches:
    assert not child.can_claim_draw()
    assert {x['opponent'] for x in branches}=={m.uci() for m in child.legal_moves}
    for x in branches:
     assert pushed(pushed(child,chess.Move.from_uci(x['opponent'])),chess.Move.from_uci(x['mate'])).is_checkmate()
   else:assert child.is_checkmate()
 ref=load(CHECKPOINT,'dsc-150m',threads=2);p=TalSearch11(ref,mode='rapid');out=[]
 for r in rows:
  if not r['proof']['changed_move']:continue
  b=replay(r);t=time.monotonic();base=p.weights(b);before=time.monotonic()-t;remaining=p.deadline-time.monotonic()
  if remaining>.002 and not p.last_stats.get('tactical_proofs',{}).get('proven_mates'):
   candidate,proof=forcing_repair(b,base,seconds=min(.015,remaining))
  else:candidate,proof=base,{'skipped':True}
  out.append({**{k:r[k] for k in ('game','fen','history','actual')},
     'baseline_move':min(base,key=lambda u:(-base[u],u)),
     'candidate_move':min(candidate,key=lambda u:(-candidate[u],u)),
     'baseline_seconds':before,'baseline_stats':p.last_stats,'proof':proof})
 (ROOT/'full-search-followup.json').write_text(json.dumps({'proof_replay_passed':True,'positions':out},indent=2)+'\n')

if __name__=='__main__':main()
