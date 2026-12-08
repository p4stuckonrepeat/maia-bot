"""Offline-only historical likelihood and one-move pressure audit of frozen DSC."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import math
import time

import chess
import numpy as np
from chessds_dsc.predictor import PositionInput
from research.unseen_benchmark import read_games, key, fingerprint, side_for

TEMPERATURES=(1.,.70,.45)
METRICS=('nll','multiclass_brier','expected_sampled_exact','top1_exact','top3_exact',
         'expected_direct_pressure','expected_quiet_pressure','expected_capture','expected_check')
ARCHIVE_SHA='4fef900575a39450bfe953fd60ede363c2d72994fdf388494374d68708588afd'

def digest(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def ring_sources(board,c):
    king=board.king(not c)
    if king is None: return 0,0
    count, attackers=0,0
    for s in chess.scan_forward(chess.BB_KING_ATTACKS[king]):
        found=board.attackers_mask(c,s)
        count+=bool(found); attackers|=found
    return count,attackers.bit_count()

def motifs(board,moves):
    c=board.turn; r0,s0=ring_sources(board,c)
    ref=board.copy(stack=False)
    features=[]
    for move in moves:
        cap=ref.is_capture(move)
        ref.push(move)
        chk=ref.is_check(); r,s=ring_sources(ref,c)
        ref.pop()
        direct=r>r0 or s>s0
        features.append((direct,direct and not chk and not cap,cap,chk))
    return np.asarray(features,dtype=np.float64)

def evaluate_probs(probs,y,f):
    if (probs<=0).any() or not np.isfinite(probs).all() or abs(probs.sum()-1.)>2e-6:
        raise ValueError('native probabilities invalid on legal set')
    l=np.log(probs)
    z=l[None,:]/np.array(TEMPERATURES)[:,None]
    z-=z.max(axis=1,keepdims=True)
    p=np.exp(z); p/=p.sum(1,keepdims=True)
    rank=np.argsort(-z,axis=1,kind='stable')
    if not np.all(rank==rank[0]):
        raise AssertionError('positive temperature unexpectedly changed rank')
    return np.column_stack((-np.log(p[:,y]),
        np.sum(p*p,axis=1)-2*p[:,y]+1.,p[:,y],
        rank[:,0]==y,np.any(rank[:,:3]==y,axis=1),p@f))

def items(games):
    for i,game in enumerate(games):
        b=game.board(); tal=side_for(game,'Tal')
        for ply,move in enumerate(game.mainline_moves()):
            if b.turn==tal:
                yield i,ply,b.copy(stack=True),move.uci()
            b.push(move)

def norm(s): return ' '.join(s.casefold().split())

def event_group(g):
    return tuple(norm(g.headers.get(k,'')) for k in ('Event','Site'))+(g.headers.get('Date','')[:4],)

def summarize(sums,counts,groups):
    n=int(counts.sum())
    observed=sums.sum(0)/n
    result={}
    for i,t in enumerate(TEMPERATURES):
        result[f'{t:.2f}']={k:float(v) for k,v in zip(METRICS,observed[i])}
    boot={}
    for unit,idx in [('game',list(range(len(counts)))),('event_site_year',groups)]:
        keys=list(dict.fromkeys(idx)); idxs={k:i for i,k in enumerate(keys)}
        if len(keys)<2: continue
        chunk=np.zeros((len(keys),len(TEMPERATURES),len(METRICS)))
        ns=np.zeros(len(keys))
        for i,k in enumerate(idx):
            chunk[idxs[k]]+=sums[i]; ns[idxs[k]]+=counts[i]
        draw=np.random.default_rng(180725).integers(len(keys),size=(4000,len(keys)))
        draws=chunk[draw].sum(1)/ns[draw].sum(1)[:,None,None]
        d=draws[:,1:,:]-draws[:,:1,:]
        ci=np.quantile(d,[.025,.975],axis=0)
        boot[unit]={f'{t:.2f}':{name:{'delta':float(observed[i,j]-observed[0,j]),
                      'ci95':[float(ci[0,i-1,j]),float(ci[1,i-1,j])]} for j,name in enumerate(METRICS)}
                    for i,t in enumerate(TEMPERATURES) if i}
        boot[unit]['n_units']=len(keys)
    return {'positions':n,'temperature':result,'paired_vs_1.00':boot}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('assets','archive','data','output'):
        p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--threads',type=int,default=5)
    p.add_argument('--batch',type=int,default=24)
    p.add_argument('--games',type=int,default=64)
    a=p.parse_args(argv)
    if min(a.threads,a.batch,a.games)<1 or a.games>64: p.error('invalid budget')
    # Deliberately only open the designated screen and public provenance manifest.
    m=json.loads((a.data/'manifest.json').read_text())
    path=a.data/'screen.pgn'; src_sha=digest(a.archive)
    if src_sha!=ARCHIVE_SHA or src_sha!=m['archive_sha256'] or digest(path)!=m['parts']['screen']['pgn_sha256']:
        raise ValueError('source hashes mismatch')
    gg=list(read_games(path))
    all_keys=[key(g) for g in gg]
    if len(gg)!=m['parts']['screen']['games'] or fingerprint(all_keys)!=m['parts']['screen']['fingerprint']:
        raise ValueError('screen manifest / PGN mismatch')
    gg=gg[:a.games]
    if len(gg)!=a.games: raise ValueError('not enough screen games')
    active=list(items(gg))
    if not active: raise ValueError('no historical decisions')
    from assets import EXPECTED
    from server import FrozenPolicy
    ref=FrozenPolicy(a.assets,a.threads)
    start=time.monotonic()
    a.output.mkdir(parents=True,exist_ok=True)
    n=len(gg)
    counts=np.zeros(n,int); sums=np.zeros((n,len(TEMPERATURES),len(METRICS)))
    late=np.zeros(n,int); late_sums=np.zeros_like(sums)
    actual_features=np.zeros(4)
    for i in range(0,len(active),a.batch):
        group=active[i:i+a.batch]
        predictions=ref.model.predict_batch([PositionInput(b) for _,_,b,_ in group])
        for (gi,ply,b,actual),pred in zip(group,predictions,strict=True):
            pp=pred.moves
            candidates=sorted(b.legal_moves,key=chess.Move.uci)
            legal=[m.uci() for m in candidates]
            if set(pp)!=set(legal) or actual not in pp or len(b.move_stack)!=ply:
                raise ValueError('causal board/ legal support/ label mismatch')
            y=legal.index(actual)
            f=motifs(b,candidates)
            v=evaluate_probs(np.array([pp[m] for m in legal]),y,f)
            actual_features+=f[y]
            sums[gi]+=v; counts[gi]+=1
            if ply>=20 and len(legal)>=2:
                late_sums[gi]+=v; late[gi]+=1
        if not i or (i//a.batch)%4==3:
            print(f'{min(i+a.batch,len(active))}/{len(active)} positions in {time.monotonic()-start:.1f}s',flush=True)
    groups=[event_group(g) for g in gg]
    report={'source_sha256':src_sha,'screen_pgn_sha256':digest(path),
            'screen_prefix_games':len(gg),'screen_prefix_fingerprint':fingerprint([key(g) for g in gg]),
            'weights_and_config':EXPECTED,'elapsed_seconds':time.monotonic()-start,
            'historical_tal_motif_rate':dict(zip(METRICS[-4:],(actual_features/counts.sum()).tolist())),
            'all':summarize(sums,counts,groups),
            'ply20plus_nonforced':summarize(late_sums,late,groups),
            'notes':['Positive temperature changes stochastic mass, not deterministic order.',
                     'Direct pressure means increasing either opponent king-ring square control or number of own king-ring attackers after the move. Quiet pressure excludes captures and checks.',
                     'Expected modalities are one-ply legal-move-weighted rates on historical boards, not independent rollout measurements.',
                     'Multiclass Brier is sum over legal moves without scaling by legal set size.',
                     'Whole-game paired bootstrap; event/site/year resampling is a sensitivity with fewer clusters.',
                     'Screen is exploratory and foundation training overlap is unverified. Reserve untouched.']}
    (a.output/'historical-temperature.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    print(json.dumps({k:report[k] for k in ('screen_prefix_games','screen_prefix_fingerprint','elapsed_seconds')},indent=2))

if __name__=='__main__': main()
