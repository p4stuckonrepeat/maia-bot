"""Bounded training-only expansion of the initial mating-opportunity screen."""
import io,json,time,zipfile
from pathlib import Path
import chess,chess.pgn
from chessds_dsc.predictor import PositionInput
from research.v12.evaluate_policy import CHECKPOINT,ROOT
from research.v6_independent.foundation_loader import load
from research.v6_independent.long_horizon import legal_distribution
from research.v11.benchmark import replay
from tal.protocol import game_id
from tal.v11_tactics import guard,mate_two_after,Budget,ProofBudget,pushed
from tal.v12_policy import forcing_repair

def main():
 start=time.monotonic();raw=Path('research/v11/assets/Tal.zip').read_bytes()
 with zipfile.ZipFile(io.BytesIO(raw)) as z:
  stream=io.StringIO('\n'.join(z.read(n).decode('latin-1') for n in z.namelist() if n.lower().endswith('.pgn')))
 rows=[];attempts=0;games=0
 while len(rows)<64 and (g:=chess.pgn.read_game(stream)) is not None:
  if g.errors or g.headers.get('Result') not in ('1-0','0-1'):continue
  side=next((c for c,n in [(True,'White'),(False,'Black')] if g.headers.get(n,'').split(',')[0].strip().lower()=='tal'),None)
  if side is None or (g.headers['Result']=='1-0')!=side:continue
  moves=list(g.mainline_moves());gid=game_id({'tal':side,'moves':[m.uci() for m in moves]})
  if int(gid[:8],16)%100>=80:continue
  games+=1;b=g.board()
  for i,m in enumerate(moves):
   if i>=len(moves)-20 and b.turn==side and b.gives_check(m):
    child=pushed(b,m)
    if not child.is_checkmate():
     attempts+=1
     try:proof=mate_two_after(child,Budget(5000,.03))
     except ProofBudget:proof=None
     if proof is not None:
      rows.append({'game':gid,'fen':b.fen(),'history':[x.uci() for x in b.move_stack],'actual':m.uci()})
      if len(rows)>=64:break
   b.push(m)
 print(json.dumps({'mined':len(rows),'games':games,'checked_roots':attempts,'seconds':time.monotonic()-start}),flush=True)
 ref=load(CHECKPOINT,'dsc-150m',threads=2);results=[]
 for i in range(0,len(rows),4):
  batch=rows[i:i+4];preds=ref.net.predict_batch([PositionInput(replay(r),time_control='rapid') for r in batch])
  for r,pred in zip(batch,preds):
   b=replay(r);p=legal_distribution(b,pred);base,e=guard(b,p,'rapid')
   tick=time.monotonic();candidate,proof=forcing_repair(b,base)
   results.append({**r,'baseline_move':min(base,key=lambda u:(-base[u],u)),
      'candidate_move':min(candidate,key=lambda u:(-candidate[u],u)),
      'repair_seconds':time.monotonic()-tick,'proof':proof,'v11_proof':e})
 (ROOT/'attack-screen.jsonl').write_text(''.join(json.dumps(r,separators=(',',':'))+'\n' for r in results))
 report={'positions':len(results),'training_games_scanned':games,'checking_roots_verified':attempts,
   'additional_proofs':sum(bool(r['proof']['proven_wins']) and not bool(r['v11_proof']['proven_mates']) for r in results),
   'changed_moves':sum(r['proof']['changed_move'] for r in results),
   'total_seconds':time.monotonic()-start,
   'limits':'Training-only mating-opportunity screen of native policy plus guard; not full search, unbiased tactical accuracy, qualification or Elo.'}
 (ROOT/'attack-screen.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)

if __name__=='__main__':main()
