"""One fixed v12 experiment: historical development + training-cohort mating proofs."""
import io,json,math,hashlib,time,zipfile
from pathlib import Path
import chess,chess.pgn
from chessds_dsc.predictor import PositionInput
from research.v6_independent.foundation_loader import load
from research.v6_independent.long_horizon import legal_distribution
from research.v11.benchmark import replay,metrics,paired
from tal.protocol import game_id
from tal.v11_policy import TalSearch11
from tal.v11_tactics import guard,mate_two_after,Budget,ProofBudget,pushed
from tal.v12_policy import forcing_repair

ROOT=Path('research/v12/policy-v1')
CHECKPOINT='/workspace/scratch/b5416dc49872/tal10-assets/dsc-150m-v1.safetensors'

def main():
 ROOT.mkdir(exist_ok=True,parents=True)
 sources=sorted(Path('research/v11/experiment-v1').glob('development-[0-9][0-9].jsonl'))
 rows=[json.loads(line) for p in sources for line in p.read_text().splitlines()]
 assert len(rows)==60 and all(r['role']=='development' for r in rows)
 raw=Path('research/v11/assets/Tal.zip').read_bytes()
 manifest={'protocol':'tal12-forcing-repair-v1','development_positions':60,'tactical_mining':'first32 fully verified checking-mate-in-two positions from training-bucket completed Tal wins only',
           'archive_sha256':hashlib.sha256(raw).hexdigest(),'source_sha256':{s:hashlib.sha256(Path(s).read_bytes()).hexdigest() for s in ['tal/v12_policy.py','tal/v11_policy.py','tal/v11_tactics.py']},
           'limits':['Development screen only; no new qualification labels consumed.','No learned weights, Stockfish or aggression/material bonuses.','Only complete mating proofs override prior choices; no Elo or evasion claim.']}
 (ROOT/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
 ref=load(CHECKPOINT,'dsc-150m',threads=2)
 search=TalSearch11(ref,mode='rapid')
 measured=[]
 for i,r in enumerate(rows):
  b=replay(r);start=time.monotonic();base=search.weights(b);before=time.monotonic()-start
  if search.deadline-time.monotonic()>.002 and not search.last_stats.get('tactical_proofs',{}).get('proven_mates'):
   candidate,proof=forcing_repair(b,base,seconds=min(.015,search.deadline-time.monotonic()))
  else:candidate,proof=base,{'skipped':True}
  result={k:r[k] for k in ('role','game','ply','fen','history','actual','phase')}
  result['policies']={n:{'move':min(p,key=lambda u:(-p[u],u)),'nll':-math.log(max(p[r['actual']],1e-12)),'probabilities':p} for n,p in [('baseline',base),('candidate',candidate)]}
  result.update(proof=proof,baseline_seconds=before)
  measured.append(result)
  if (i+1)%6==0:
   path=ROOT/('development-'+str((i+1)//6).zfill(2)+'.jsonl')
   path.write_text(''.join(json.dumps(x,separators=(',',':'))+'\n' for x in measured[-6:]))
   print(json.dumps({'development_done':i+1,'changed':sum(x['policies']['baseline']['move']!=x['policies']['candidate']['move'] for x in measured)}),flush=True)
 # Mine only the training partition, using fully checked legal mating trees.
 with zipfile.ZipFile(io.BytesIO(raw)) as z:text='\n'.join(z.read(n).decode('latin-1') for n in z.namelist() if n.lower().endswith('.pgn'))
 stream=io.StringIO(text);tactics=[]
 while len(tactics)<32 and (g:=chess.pgn.read_game(stream)) is not None:
  if g.errors or g.headers.get('Result') not in ('1-0','0-1'):continue
  side=next((c for c,n in [(True,'White'),(False,'Black')] if g.headers.get(n,'').split(',')[0].strip().lower()=='tal'),None)
  if side is None or (g.headers['Result']=='1-0')!=side:continue
  moves=list(g.mainline_moves());gid=game_id({'tal':side,'moves':[m.uci() for m in moves]})
  if int(gid[:8],16)%100>=80 or len(moves)<3:continue
  b=g.board()
  for m in moves[:-3]:b.push(m)
  if b.turn!=side or not b.gives_check(moves[-3]):continue
  try:proof=mate_two_after(pushed(b,moves[-3]),Budget(50000,.2))
  except ProofBudget:continue
  if proof is not None:tactics.append({'game':gid,'fen':b.fen(),'history':[m.uci() for m in b.move_stack],'actual':moves[-3].uci()})
 tactical=[]
 for i in range(0,len(tactics),4):
  batch=tactics[i:i+4];preds=ref.net.predict_batch([PositionInput(replay(r),time_control='rapid') for r in batch])
  for r,pred in zip(batch,preds):
   b=replay(r);p=legal_distribution(b,pred);base,e=guard(b,p,'rapid');candidate,proof=forcing_repair(b,base)
   record={**r,'baseline_move':min(base,key=lambda u:(-base[u],u)),'candidate_move':min(candidate,key=lambda u:(-candidate[u],u)),'proof':proof,'v11_proof':e}
   # Root guard experiment only, not a claim about full v11 search strength.
   tactical.append(record)
 (ROOT/'tactics.jsonl').write_text(''.join(json.dumps(x,separators=(',',':'))+'\n' for x in tactical))
 report={'protocol':manifest['protocol'],'development':{n:metrics(measured,n) for n in ('baseline','candidate')},'paired':paired(measured,'candidate','baseline'),
         'changed_development_moves':sum(r['policies']['baseline']['move']!=r['policies']['candidate']['move'] for r in measured),
         'tactical_positions':len(tactical),'new_completed_proofs':sum(bool(r['proof']['proven_wins']) and not bool(r['v11_proof']['proven_mates']) for r in tactical),
         'tactical_move_changes':sum(r['proof']['changed_move'] for r in tactical),'promoted':False,'limits':manifest['limits']+['Tactical comparison isolates the proof layer on native priors, not full search or games.']}
 (ROOT/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2),flush=True)

if __name__=='__main__':main()
