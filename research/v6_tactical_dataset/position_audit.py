"""Audit exact causal board overlap against the known v2 train/validation archive."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import chess
from research.v6_independent.split_guard import classifier_inputs,digest
from research.v6_tactical_dataset.adjudicate import validate
from research.v6_tactical_dataset.metrics import read

def key(b):return ' '.join(b.fen().split()[:4])

def main():
    q=argparse.ArgumentParser(description=__doc__)
    q.add_argument('--archive',type=Path,required=True)
    q.add_argument('--fixtures',type=Path,nargs='+',required=True)
    q.add_argument('--out',type=Path,required=True)
    a=q.parse_args()
    train,val,_,published=classifier_inputs(a.archive)
    parts={}; query=set(); seen=set(); seen_games=set()
    for path in a.fixtures:
        if 'reserve' in str(path.resolve()).lower():raise ValueError('reserve not allowed')
        data=read(path); split={r['split'] for r in data.values()}
        if len(split)!=1:raise ValueError('one role required per fixture file')
        role=split.pop(); ids={key(validate(r)[1]) for r in data.values()}; games={r['game_id'] for r in data.values()}
        if role in parts or len(ids)!=len(data) or ids&seen or games&seen_games:
            raise ValueError('board or game overlap across splits')
        query.update(ids);seen.update(ids);seen_games.update(games)
        parts[role]=(ids,digest(path))
    found=defaultdict(set)
    checked={}
    for role,rows in [('v2_train',train),('v2_validation',val),('published_v2_test',published)]:
        cnt=0
        for g in rows:
            b=chess.Board()
            for u in g['moves']:
                if b.turn==g['tal'] and b.ply()>=24:
                    f=key(b)
                    if f in query:found[role].add(f)
                    cnt+=1
                b.push_uci(u)
        checked[role]=cnt
    summary={'audit':'side-to-move FEN first four fields, post-ply-24 Tal turns only; no evaluation or filtering by outcomes',
             'scanned_anchor_counts':checked,
             'parts':{role:{'fixtures':len(fens),'sha256':d,
                       'exact_overlap':{x:len(fens&found[x]) for x in checked}} for role,(fens,d) in parts.items()},
             'limits':'Cannot disprove exposure via all upstream pretraining, other identical score versions, or different historical archives.'}
    with a.out.open('x') as out:json.dump(summary,out,indent=2,allow_nan=False);out.write('\n')
    print(summary,flush=True)
if __name__=='__main__':main()
