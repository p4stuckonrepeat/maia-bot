"""Paired gameplay-quality audit: checksum-verified local Toby predictions, frozen across revisions.

All checked-in PGNs used here are prior-exposed development controls, not an independent holdout.
Run `python -m players.audit_gameplay_quality capture DIRECTORY --toby-dir /path/to/worker`
then `python -m players.audit_gameplay_quality score DIRECTORY --label baseline` in the pinned baseline
checkout and `... --label candidate` in the candidate checkout. Compare outputs by id.
"""
import argparse, json, math, os, re, sys, time
from pathlib import Path
from unittest.mock import patch
import chess, chess.pgn
import numpy as np
from profiles import extension_play as play, extension_intent as intent, toby_style
from profiles.players import repertoire
from profiles.toby import Toby

REPO=Path(__file__).resolve().parents[1]
pgn=REPO/'extension/style-2-examples.pgn'
fixtures=[('tal','6rk/7p/6q1/1p1pN3/3P1b2/2P5/1P5P/4RQ1K b - - 3 31','Bxe5','Qc2',None),('hikaru','8/4kp1p/1PP5/4q1p1/4P2P/r5P1/P4Q1K/4R3 w - - 0 40','Rf1','c7',12.5)]
profiles=json.loads((REPO/'profiles/alter_egos.json').read_text())

def cases():
 with pgn.open() as f:
  num=0
  while g:=chess.pgn.read_game(f):
   num+=1
   name='tal' if any('Tal' in g.headers[c] for c in ('White','Black')) else 'hikaru'
   nodes=list(g.mainline())
   j=next(i for i,n in enumerate(nodes) if 'Estimated move probability' in n.comment)
   clk=re.search(r'([0-9.]+) seconds left on the player clock',g.comment)
   for off,n in enumerate(nodes[j:j+5:2]):
    b=n.parent.board()
    yield dict(id=f'G{num:02d}-{off}',group=f'G{num:02d}',name=name,root=b.root().fen(),history=[m.uci() for m in b.move_stack],played=n.move.uci(),bad=None,clock=float(clk.group(1)) if clk and off==0 else None,kind='published development excerpt',history_scope='excerpt only')
 for i,(name,fen,actual,bad,clock) in enumerate(fixtures):
  b=chess.Board(fen)
  yield dict(id=f'R{i+1}',group=f'R{i+1}',name=name,root=fen,history=[],played=b.parse_san(actual).uci(),bad=b.parse_san(bad).uci(),clock=clock,kind='published bad-uplift FEN',history_scope='bare FEN, not original full game')
 for name in ['tal','hikaru']:
  b=chess.Board('7k/8/5KQ1/8/8/8/8/8 w - - 0 1')
  yield dict(id=f'M-{name}',group=f'M-{name}',name=name,root=b.fen(),history=[],played='g6g7',bad='g6g5',clock=5.,kind='synthetic mate regression',history_scope='bare FEN')

def board(row):
 b=chess.Board(row['root']);
 for u in row['history']: b.push_uci(u)
 return b

def capture(directory, toby_dir):
 worker=Toby(str(toby_dir))
 rows=[]
 try:
  for row in cases():
   b=board(row);name=row['name'];c=row['clock'];control='bullet' if name=='hikaru' else 'rapid';base=60 if name=='hikaru' else 600
   if repertoire(profiles[name],b): print('book bypass',row['id']);continue
   if control=='bullet': c,o=play.bullet_clocks(b.ply(),c,None)
   else: o=None
   ms=list(b.legal_moves)
   start=time.perf_counter();raw=worker.predict(b,ms,base,c,o,timeout=10,rating=profiles[name]['rating'],control=control,increment=0)
   if raw is None: print('prediction failed',row['id']);continue
   row.update(c=c,o=o,control=control,base=base,raw=raw,moves=[m.uci() for m in ms],model_ms=round((time.perf_counter()-start)*1000,1))
   rows.append(row); print(row['id'],row['name'],row['model_ms'],flush=True)
 finally:worker.close()
 (directory/'paired_raw.json').write_text(json.dumps(rows))

def immediate_mate_mass(b,ms,p):
 work=b.copy(stack=False);own=opp=0.
 for m,w in zip(ms,p):
  if not w: continue
  work.push(m)
  if work.is_checkmate(): own+=w
  else:
   for reply in list(work.legal_moves):
    work.push(reply);mate=work.is_checkmate();work.pop()
    if mate: opp+=w;break
  work.pop()
 return own,opp

def score(directory, label, observed_clock=False):
 heads=toby_style.load_heads(); rows=json.loads((directory/'paired_raw.json').read_text());result=[]
 for row in rows:
  b=board(row);name=row['name'];ms=[chess.Move.from_uci(u) for u in row['moves']]; assert all(b.is_legal(m) for m in ms)
  assert b.fen()==board(row).fen()
  c=row['c'];raw=row['raw']; control=row['control']; clock=c if name=='hikaru' else None
  decision_clock=row['clock'] if observed_clock else clock
  w=toby_style.weights(b,ms,raw,clock,control,heads[name]); p=play.adjust(name,b,ms,list(w),decision_clock,control=control,extension=True)
  if label=='ablation':
   with patch.object(intent,'motif',return_value=''):
    p=play.adjust(name,b,ms,list(w),decision_clock,control=control,extension=True)
  z=np.asarray(p,dtype=float); assert np.isfinite(z).all() and (z>=0).all() and z.sum()>0
  z=z/z.sum();assert all((r>0 or v==0) for r,v in zip(raw,z)); i=row['moves'].index(row['played']);bad=row['moves'].index(row['bad']) if row['bad'] else None
  own,opp=immediate_mate_mass(b,ms,z)
  result.append(dict(id=row['id'],group=row['group'],name=name,kind=row['kind'],mass=float(z[i]),rank=int(1+sum(v>z[i] for v in z)),nll=-math.log(max(1e-12,float(z[i]))),bad_mass=float(z[bad]) if bad is not None else None,own_mate_mass=own,opp_mate_mass=opp,probs=z.tolist(),support=int(sum(z>0)),top=row['moves'][int(z.argmax())]))
 (directory/(label+'.json')).write_text(json.dumps(result,indent=2)); print(label,len(result))

if __name__ == '__main__':
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('mode', choices=['capture','score'])
 parser.add_argument('directory',type=Path)
 parser.add_argument('--toby-dir',type=Path,default=Path(os.environ.get('TOBY_DIR','/toby')))
 parser.add_argument('--label',default='candidate')
 parser.add_argument('--observed-clock',action='store_true',help='Use recorded clock (including unknown) for the updated decision heuristics; preserve model conditioning.')
 args=parser.parse_args();args.directory.mkdir(parents=True,exist_ok=True)
 if args.mode=='capture': capture(args.directory,args.toby_dir)
 else: score(args.directory,args.label,args.observed_clock)
