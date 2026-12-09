"""Freeze offline v6 historical-prefix predictions before any tactical verdict."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import tempfile

import chess


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def allowed(path):
    if any('reserve' in part.casefold() for part in path.resolve().parts):
        raise ValueError('reserve data are not permitted in this reference pass')
    return path


def replay(row):
    if not isinstance(row['id'],str) or not row['id'] or not isinstance(row['game_id'],str) or not row['game_id']:
        raise ValueError('missing stable row or game identifier')
    if not isinstance(row['split'],str) or not row['split'] or 'reserve' in row['split'].casefold():
        raise ValueError('invalid or reserved split')
    moves=row['history']
    if not isinstance(moves,list) or type(row['ply']) is not int or len(moves)!=row['ply']:
        raise ValueError('invalid prefix length')
    board=chess.Board()
    for u in moves:
        move=chess.Move.from_uci(u)
        if move.uci()!=u or move not in board.legal_moves:
            raise ValueError('fixture prefix contains illegal or noncanonical UCI')
        board.push(move)
    side='white' if board.turn else 'black'
    if board.fen()!=row['fen'] or row['side']!=side:
        raise ValueError('history, FEN and side do not agree')
    legal=sorted(m.uci() for m in board.legal_moves)
    alternatives=[ent['move'] for ent in row['alternatives']]
    if board.is_game_over() or not alternatives or alternatives[0]!=row['actual']:
        raise ValueError('fixture needs playable board and historical move first')
    if len(set(alternatives))!=len(alternatives) or not set(alternatives).issubset(legal):
        raise ValueError('duplicate or illegal fixture alternatives')
    return board,legal,alternatives


def distribution(values, legal):
    if set(values)!=set(legal):
        raise ValueError('reference and python-chess legal supports do not match')
    p=[float(values[u]) for u in legal]
    if not all(math.isfinite(x) and 0<=x<=1 for x in p) or abs(math.fsum(p)-1)>1e-6:
        raise ValueError('invalid reference probability distribution')
    return p


def rank(values, *, positive_only=False):
    return {u:i for i,u in enumerate(sorted((u for u in values if not positive_only or values[u]>0),
                                    key=lambda u:(-values[u],u)),1)}


def score_row(row, policy):
    board,legal,alternatives=replay(row)
    # Only the causal board is passed to the reference. No outcome, candidate tags,
    # motif, alternate costs, adjudication, or future labels enter this call.
    if policy.book or not policy.style or policy.mode!='review':
        raise ValueError('expected frozen review-match weights with opening book disabled')
    raw=policy.raw_probs(board)
    styled=policy.weights(board)
    raw_p=distribution(raw,legal)
    style_p=distribution(styled,legal)
    rr,sr=rank(raw),rank(styled,positive_only=True)
    if len(sr)!=min(8,len(legal)) or not set(sr).issubset(rr):
        raise ValueError('unexpected v6 unbooked study candidate support')
    raw_pick=next(iter(rr)); weighted_pick=next(iter(sr))
    if policy(board)!=weighted_pick:
        raise ValueError('weighted deterministic recommendation disagrees with pinned offline policy')
    return {k:row[k] for k in ('id','game_id','split','ply','fen','side','actual')} | {
       'raw_pick':raw_pick,'weighted_pick':weighted_pick,'in_book':bool(policy.in_book(board)),
       'legal':legal,'raw_probs':raw_p,'style_weights':style_p,'shortlist':list(sr),
       'alternatives':[{'move':u,'raw_probability':raw[u],'style_weight':styled[u],
                        'raw_rank':rr[u],'style_rank':sr.get(u),'shortlisted':u in sr} for u in alternatives]}


def freeze(fixture,output,policy,provenance):
    fixture=allowed(fixture)
    output=allowed(output)
    manifest=output.with_suffix('.manifest.json')
    if output.exists() or manifest.exists():
        raise FileExistsError('refusing to overwrite an existing frozen reference')
    fixture_sha=digest(fixture)
    ids=set(); games={}; row_keys=set()
    counts=Counter(); covered=Counter()
    output.parent.mkdir(parents=True,exist_ok=True)
    temp=seal_temp=None
    try:
        with fixture.open() as inp, tempfile.NamedTemporaryFile(mode='w',dir=output.parent,delete=False) as out:
            temp=Path(out.name)
            for line in inp:
                if not line.strip(): raise ValueError('unexpected blank line in fixture')
                row=json.loads(line)
                rid,gid,split,ply=(row[k] for k in ('id','game_id','split','ply'))
                if rid in ids or (gid,ply) in row_keys: raise ValueError('duplicate fixture decision')
                if gid in games and games[gid]!=split: raise ValueError('game leaks across fixture splits')
                result=score_row(row,policy)
                ids.add(rid); row_keys.add((gid,ply));games[gid]=split
                counts[split]+=1
                covered[split]+=sum(x['shortlisted'] for x in result['alternatives'])
                out.write(json.dumps(result,allow_nan=False,separators=(',',':'))+'\n')
                if len(ids)%100==0: print(f'reference {len(ids)} verified decisions',flush=True)
        if not ids or digest(fixture)!=fixture_sha:
            raise ValueError('empty or mutated frozen fixture')
        seal={'fixture_sha256':fixture_sha,'reference_sha256':digest(temp),'positions':len(ids),'games':len(games),
              'positions_by_split':dict(counts),'listed_alternatives_admitted_by_split':dict(covered),
              'rank_ties':'descending score then UCI ascending; shortlist admission inherited from official top-k',
              'provenance':provenance,'scope':'unbooked frozen v6 only; no oracle verdicts or reserve opened'}
        with temp.open('rb') as f:
            if sum(1 for _ in f)!=len(ids): raise ValueError('incomplete frozen output')
        with tempfile.NamedTemporaryFile(mode='w',dir=output.parent,delete=False) as marker:
            seal_temp=Path(marker.name)
            marker.write(json.dumps(seal,indent=2,allow_nan=False)+'\n')
        temp.replace(output)
        seal_temp.replace(manifest)
        return seal
    finally:
        if temp is not None: temp.unlink(missing_ok=True)
        if seal_temp is not None: seal_temp.unlink(missing_ok=True)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fixture',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--checkpoint',type=Path,required=True)
    p.add_argument('--threads',type=int,default=3)
    a=p.parse_args(argv)
    from research.v6_independent import model
    policy=model.load(checkpoint_path=a.checkpoint,threads=a.threads,mode='review',style=True,book=False)
    print(json.dumps(freeze(a.fixture,a.output,policy,{
        'checkpoint_sha256':model.SHA,'maia3_runtime_commit':model.CODE,
        'reference_module_sha256':digest(Path(model.__file__)),
        'settings':'fixed 2800/2600, 8 official candidates, style 1.2, aggression 1.4, book disabled; deterministic argmax of stochastic study weights'}),indent=2),flush=True)


if __name__=='__main__': main()
