"""Bounded mode-labeled LoRA pilot, frozen DSC foundation, no live deployment."""
import io,json,hashlib,time,zipfile,math,argparse
from pathlib import Path
from collections import Counter,defaultdict
import chess,chess.pgn,numpy as np,torch
from research.v10.fit_style import archive
from tal.protocol import game_id
from tal.v11_adapter import install
from research.v11.train_neural import sequences,objective as foundation_objective,batch
from research.v11.benchmark import replay,metrics

def objective(logits,wdl,teacher,teacher_wdl,target,legal):
 if len(target)%9:raise ValueError('v14 requires intact nine-decision blocks')
 ce=torch.nn.functional.cross_entropy(logits,target,reduction='none').reshape(-1,9)
 windows=sum(weight*ce.unfold(1,n,1).mean(-1).max(-1).values.mean() for n,weight in ((3,.2),(5,.2),(7,.3)))
 return foundation_objective(logits,wdl,teacher,teacher_wdl,target,legal)+windows

MODES=('bullet' ,'blitz','rapid','classical')
def label(event):
 import re
 found=set(re.findall(r'\b(bullet|blitz|rapid|classical)\b',event.lower()))
 return next(iter(found)) if len(found)==1 else None

def context(row):
 if row.get('mode') not in MODES:raise ValueError('explicit supported mode required')
 return row['mode']

def prepare(source):
 (original_train,_,_),_,digest=archive(source)
 accepted={game_id(g):g for g in original_train};tagged={};conflicts=set()
 with zipfile.ZipFile(source) as z:stream=io.StringIO('\n'.join(z.read(n).decode('latin-1') for n in z.namelist() if n.lower().endswith('.pgn')))
 while (g:=chess.pgn.read_game(stream)) is not None:
  mode=label(g.headers.get('Event',''))
  if mode is None or g.errors:continue
  side=next((c for c,n in [(True,'White'),(False,'Black')] if g.headers.get(n,'').split(',')[0].strip().lower()=='tal'),None)
  if side is None:continue
  item={'moves':[m.uci() for m in g.mainline_moves()],'tal':side};gid=game_id(item)
  if gid not in accepted:continue
  if gid in tagged and tagged[gid]['mode']!=mode:conflicts.add(gid)
  tagged[gid]={**accepted[gid],'mode':mode,'event':g.headers.get('Event'),'clock_annotation':g.headers.get('TimeControl')}
 groups=defaultdict(list)
 for gid,g in tagged.items():
  if gid in conflicts:continue
  rr=sequences([g],9)
  if len(rr)!=9:continue
  for r in rr:r.update(mode=g['mode'],event=g['event'],clock_annotation=g['clock_annotation'])
  groups[g['mode']].append((gid,rr))
 train=[];valid=[]
 for mode,games in sorted(groups.items()):
  ordered=sorted(games,key=lambda x:hashlib.sha256(('tal12-mode-split-v1:'+x[0]).encode()).hexdigest())
  n=max(2,len(ordered)//5) if len(ordered)>=4 else 0
  valid.extend(r for _,rs in ordered[:n] for r in rs);train.extend(r for _,rs in ordered[n:] for r in rs)
 # Reject entire evaluation sequences when their opening prefix or exact positions leak.
 prefixes={tuple(r['history'][:24]) for r in train};fens={' '.join(r['fen'].split()[:4]) for r in train}
 clean=[]
 for i in range(0,len(valid),9):
  block=valid[i:i+9]
  if not any(tuple(r['history'][:24]) in prefixes or ' '.join(r['fen'].split()[:4]) in fens for r in block):clean+=block
 assert not {r['game'] for r in train}&{r['game'] for r in clean}
 return train,clean,{'archive_sha256':digest,'conflicting_game_labels_excluded':len(conflicts),'validation_sequences_removed':(len(valid)-len(clean))//9}

def encode(net,rows):
 from chessds_dsc.predictor import PositionInput
 enc=[];targets=[]
 for r in rows:
  e=net._encode(PositionInput(replay(r),time_control=context(r)));enc.append(e);targets.append(dict(e['legal_pairs'])[r['actual']])
 return {'tokens':torch.from_numpy(np.stack([e['tokens'] for e in enc])), 'legal':torch.from_numpy(np.stack([e['legal'] for e in enc])).bool(),
 **{k:torch.tensor([e[k] for e in enc],dtype=torch.float32 if k.startswith('elo_') else torch.long) for k in ('elo_mover','elo_opp','tc','rsys','venue','hist_count')},'target':torch.tensor(targets)}

def sequence_rate(rows,n):
 groups=defaultdict(list)
 for r in rows:groups[r['game']].append(r)
 hits=total=0
 for rr in groups.values():
  rr.sort(key=lambda r:r['ply'])
  for i in range(len(rr)-n+1):
   window=rr[i:i+n]
   if any(r['ply']!=window[0]['ply']+2*j for j,r in enumerate(window)):continue
   total+=1;hits+=all(r['policies']['candidate']['move']==r['actual'] for r in window)
 return {'exact':hits,'windows':total}

@torch.no_grad()
def evaluate(net,rows):
 from chessds_dsc.predictor import PositionInput
 out=[]
 for i in range(0,len(rows),6):
  rr=rows[i:i+6];preds=net.predict_batch([PositionInput(replay(r),time_control=context(r)) for r in rr])
  for r,p in zip(rr,preds,strict=True):
   if p.inputs.time_control!=context(r):raise ValueError('inference mode mismatch')
   out.append({**r,'policies':{'candidate':{'move':min(p.moves,key=lambda u:(-p.moves[u],u)),'nll':-math.log(max(p.moves[r['actual']],1e-12))}}})
 scores={}
 for mode in sorted({context(r) for r in out}):
  rr=[r for r in out if context(r)==mode];scores[mode]=metrics(rr,'candidate');scores[mode]['sequences']['7']=sequence_rate(rr,7)
 return out,scores

def main():
 a=argparse.ArgumentParser();a.add_argument('--checkpoint',required=True,type=Path);a.add_argument('--output',required=True,type=Path);a.add_argument('--steps',type=int,default=48);a.add_argument('--max-seconds',type=int,default=150);args=a.parse_args()
 if not 1<=args.steps<=48 or not 1<=args.max_seconds<=150:raise ValueError('pilot budget exceeded')
 torch.manual_seed(120012);args.output.mkdir(parents=True,exist_ok=True)
 train,valid,meta=prepare(Path('research/v11/assets/Tal.zip'))
 manifest={**meta,'train':train,'validation':valid,'learning_rate':2e-4,'steps_limit':args.steps,'training_seconds_limit':args.max_seconds,'mode_rule':'Unique explicit Event word only; event category, NOT exact historical clock. Missing/ambiguous labels excluded. Original training partition only; new development split; not fresh qualification.','limits':['No invented Bullet data.','Nine consecutive own decisions per game; historical teacher-forced histories, not autonomous game reasoning.','Unknown upstream pretraining overlap.']}
 (args.output/'manifest.json').write_text(json.dumps(manifest,separators=(',',':'))+'\n')
 if not train or not valid:raise ValueError('insufficient labeled data')
 from research.v6_independent.foundation_loader import load
 ref=load(args.checkpoint,'dsc-150m',threads=2)
 base_rows,baseline=evaluate(ref.net,valid);data=encode(ref.net,train);mods=install(ref.net.model)
 params={n:p for n,p in ref.net.model.named_parameters() if p.requires_grad};opt=torch.optim.AdamW(params.values(),lr=2e-4,weight_decay=.02)
 counts=Counter(r['mode'] for r in train);weights=torch.tensor([1/counts[train[i]['mode']] for i in range(0,len(train),9)],dtype=torch.double)
 generator=torch.Generator().manual_seed(120013);started=time.monotonic();steps=0;losses=[]
 while steps<args.steps and time.monotonic()-started<args.max_seconds:
  ids=torch.multinomial(weights,1,replacement=True,generator=generator);indices=(ids[:,None]*9+torch.arange(9)[None,:]).flatten();kw,target=batch(data,indices)
  for m in mods:m.enabled=False
  with torch.no_grad():teacher,wdl_teacher=ref.net.model(**kw)
  for m in mods:m.enabled=True
  logits,wdl=ref.net.model(**kw);loss=objective(logits,wdl,teacher,wdl_teacher,target,kw['legal'])
  if not torch.isfinite(loss):raise ValueError('nonfinite loss')
  opt.zero_grad();loss.backward();torch.nn.utils.clip_grad_norm_(params.values(),1.);opt.step();steps+=1;losses.append(float(loss.detach()))
  print(json.dumps({'step':steps,'loss':losses[-1],'seconds':round(time.monotonic()-started,2)}),flush=True)
 elapsed=time.monotonic()-started
 torch.save({'protocol':'tal14-research-resume-only','parameters':{n:p.detach().clone() for n,p in params.items()},'optimizer':opt.state_dict(),'sampler_rng':generator.get_state(),'torch_rng':torch.get_rng_state(),'steps':steps},args.output/'last-research.pt')
 rows,score=evaluate(ref.net,valid)
 passed=all(mode in score and score[mode]['games']>=2 and score[mode]['nll']<=b['nll']-.005 and score[mode]['exact']>=b['exact'] and all(score[mode]['sequences'][n]['exact']>=b['sequences'][n]['exact'] for n in ('3','5','7')) for mode,b in baseline.items())
 report={**meta,'baseline':baseline,'candidate':score,'completed_steps':steps,'training_seconds':elapsed,'loss_first':losses[0] if losses else None,'loss_last':losses[-1] if losses else None,'trainable_parameters':sum(p.numel() for p in params.values()),'passes_development_gate':passed,'promoted':False,'train_mode_positions':dict(counts),'validation_mode_positions':dict(Counter(context(r) for r in valid)),'limits':manifest['limits']}
 (args.output/'report.json').write_text(json.dumps(report,indent=2)+'\n');(args.output/'decisions.jsonl').write_text(''.join(json.dumps(r,separators=(',',':'))+'\n' for r in rows))
 if passed:torch.save({'protocol':'tal14-mode-personalization-v1','parameters':{n:p.detach().clone() for n,p in params.items()},'rank':4,'depth':2,'source_checkpoint_sha256':'66b21d7882bb3fb9737bc798e709671325838e5469ed6bfcf114b3abbcb48e24'},args.output/'candidate.pt')
 print(json.dumps(report,indent=2),flush=True)
if __name__=='__main__':main()
