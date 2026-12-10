"""One fixed, training-only style experiment; no runtime promotion or engine."""
import json,math,hashlib
from pathlib import Path
import chess,numpy as np
from scipy.optimize import minimize
from research.v10.fit_style import archive
from tal.protocol import game_id
from tal.v10_style import FEATURES,features
from research.v11.benchmark import metrics,paired,replay
ROOT=Path('research/v12/contrast-style-v1')
CAP=.15

def apply(board,p,w,mode='rapid'):
 if mode not in ('bullet','blitz','rapid','classical'):raise ValueError('unknown mode')
 if len(w)!=len(FEATURES) or any(not math.isfinite(float(x)) for x in w):raise ValueError('invalid weights')
 if set(p)!={m.uci() for m in board.legal_moves} or any(not math.isfinite(v) or v<0 for v in p.values()) or abs(sum(p.values())-1)>2e-6:raise ValueError('invalid legal policy')
 if mode=='bullet' or max(p.values())>=1-1e-12:return dict(p)
 q={u:v*math.exp(max(-CAP,min(CAP,sum(a*b for a,b in zip(w,features(board,chess.Move.from_uci(u)),strict=True))))) for u,v in p.items()}
 z=sum(q.values());return {u:v/z for u,v in q.items()}

def main():
 ROOT.mkdir(parents=True,exist_ok=True)
 manifest={'protocol':'tal-contrast-v1','ridge':.05,'logit_cap':CAP,'training_game_cap':600,'position_window':[24,100],'comparison':'within-game paired actual Tal/opponent move features; outcome and opponent-strength confounds remain','features':list(FEATURES),'promoted':False}
 (ROOT/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
 (train,_,_),skipped,digest=archive(Path('research/v11/assets/Tal.zip'))
 games=sorted(train,key=lambda g:hashlib.sha256(('contrast-v1:'+game_id(g)).encode()).hexdigest())[:600]
 pairs=[];ids=[]
 for g in games:
  b=chess.Board();pending=None
  for ply,u in enumerate(g['moves']):
   m=b.parse_uci(u)
   if 24<=ply<100:
    x=np.array(features(b,m))
    if pending is None:pending=(b.turn,x)
    else:
     c,y=pending;pending=None
     if c!=b.turn:pairs.append(y-x if c==g['tal'] else x-y);ids.append(game_id(g))
   b.push(m)
 x=np.stack(pairs)
 def loss(w):
  z=x@w;value=np.logaddexp(0,-z).mean()+.025*(w@w)
  grad=-(x.T@(1/(1+np.exp(np.clip(z,-40,40)))))/len(x)+.05*w
  return value,grad
 fit=minimize(loss,np.zeros(len(FEATURES)),jac=True,method='L-BFGS-B',options={'maxiter':150,'ftol':1e-10})
 if not fit.success:raise RuntimeError(fit.message)
 artifact={'features':list(FEATURES),'weights':fit.x.tolist(),'cap':CAP,'enabled':False,'train_game_ids':sorted(set(ids)),'archive_sha256':digest,'pairs':len(pairs),'loss':float(fit.fun)}
 (ROOT/'candidate.json').write_text(json.dumps(artifact,indent=2)+'\n')
 rows=[]
 for p in sorted(Path('research/v12/policy-v1').glob('development-[0-9][0-9].jsonl')):
  for line in p.read_text().splitlines():
   r=json.loads(line);assert r['role']=='development' and r['game'] not in set(ids)
   base=r['policies']['baseline']['probabilities'];q=apply(replay(r),base,fit.x)
   r['policies']={n:{'move':min(p,key=lambda u:(-p[u],u)),'nll':-math.log(max(p[r['actual']],1e-12)),'probabilities':p} for n,p in [('baseline',base),('candidate',q)]};rows.append(r)
 (ROOT/'decisions.jsonl').write_text(''.join(json.dumps(r,separators=(',',':'))+'\n' for r in rows))
 b=metrics(rows,'baseline');c=metrics(rows,'candidate');report={'baseline':b,'candidate':c,'paired':paired(rows,'candidate','baseline'),'changed_moves':sum(r['policies']['baseline']['move']!=r['policies']['candidate']['move'] for r in rows),'training_pairs':len(pairs),'training_games':len(set(ids)),'promoted':False,'limits':['Cached full-v11 search outputs; not fresh live-v12 inference.','No qualification or clocked games; no Elo or detection claim.','Historical foundation pretraining overlap unknown.']}
 (ROOT/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2),flush=True)
if __name__=='__main__':main()
