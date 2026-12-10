"""Secondary check on already-published mode cohort; no fitting or new labels."""
import json,math
from pathlib import Path
from research.v12.contrast_style import ROOT,apply
from research.v11.benchmark import metrics,paired,replay

def main():
 a=json.loads((ROOT/'candidate.json').read_text());train=set(a['train_game_ids']);groups={};excluded=[]
 for path in sorted(Path('research/v11/mode-holdout-v1').glob('decisions-*.jsonl')):
  for line in path.read_text().splitlines():
   r=json.loads(line)
   if r['game'] in train:excluded.append(r['game']);continue
   p=r['policies']['conditioned']['probabilities'];q=apply(replay(r),p,a['weights'],r['mode'])
   r['policies']={n:{'move':min(p,key=lambda u:(-p[u],u)),'nll':-math.log(max(p[r['actual']],1e-12))} for n,p in [('baseline',p),('candidate',q)]}
   groups.setdefault(r['mode'],[]).append(r)
 out={'limits':['Previously exposed cohort, not fresh qualification.','Native policy distributions, not full v12 search or clocked games.','Training is not mode-specific; mode is used only for evaluation and Bullet exclusion.'],'training_overlap_games_excluded':len(set(excluded)),'modes':{}}
 for mode,rows in groups.items():
  out['modes'][mode]={'baseline':metrics(rows,'baseline'),'candidate':metrics(rows,'candidate'),'changed_moves':sum(r['policies']['baseline']['move']!=r['policies']['candidate']['move'] for r in rows)}
  if len({r['game'] for r in rows})>1:out['modes'][mode]['paired']=paired(rows,'candidate','baseline')
 (ROOT/'mode-check.json').write_text(json.dumps(out,indent=2)+'\n');print(json.dumps(out,indent=2))
if __name__=='__main__':main()
