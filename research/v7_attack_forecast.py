"""Offline forecast of pressure and persistence from completed historical games.

The model only sees queried-player position snapshots through the decision
board. Future plies are used solely to label completed-game examples.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
from itertools import islice
import json
from pathlib import Path
import random

import chess
import chess.pgn
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

SEED=7251
WINDOW=8
STEPS=3
NAMES=('direct_pressure','quiet_pressure','capture','check','durable_ring_gain')
MODES=('snapshot','ordered','shuffled')
VALUES={1:1,2:3.2,3:3.3,4:5,5:9}

def sha(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def games(path):
    with path.open() as f:
        while g:=chess.pgn.read_game(f):
            if g.errors: raise ValueError(f'PGN parse failure in {path.name}')
            yield g

def ring(b,side):
    king=b.king(not side)
    if king is None: return 0
    return sum(bool(b.attackers_mask(side,q)) for q in chess.scan_forward(chess.BB_KING_ATTACKS[king]))

def pressure_sources(b,side):
    king=b.king(not side)
    if king is None: return 0
    attackers=0
    for s in chess.scan_forward(chess.BB_KING_ATTACKS[king]):
        attackers|=b.attackers_mask(side,s)
    return attackers.bit_count()

def snapshot(b,side):
    counts=lambda c:[len(b.pieces(k,c)) for k in VALUES]
    own=counts(side); enemy=counts(not side)
    material=lambda x:sum(v*c for v,c in zip(VALUES.values(),x))
    enemy_king=b.king(not side); own_king=b.king(side)
    dst=lambda k: chess.square_file(k)/7 if k is not None else .5
    scale=(8,2,2,2,1)
    center=0
    for s in (chess.D4,chess.E4,chess.D5,chess.E5):
        center+=bool(b.attackers_mask(side,s))-bool(b.attackers_mask(not side,s))
    return np.asarray([*(a/d for a,d in zip(own,scale)),*(a/d for a,d in zip(enemy,scale)),
        np.clip((material(own)-material(enemy))/9,-2,2),ring(b,side)/8,ring(b,not side)/8,
        pressure_sources(b,side)/8,pressure_sources(b,not side)/8,center/4,
        dst(own_king),dst(enemy_king),min(1.5,b.legal_moves.count()/45),float(b.is_check()),
        min(1.,b.ply()/100),float(b.has_castling_rights(side)),float(b.has_castling_rights(not side))],dtype=np.float32)

def seq_features(entries,i):
    # Right-aligned; unavailable prefix repeats earliest observable snapshot.
    wanted=entries[max(0,i-WINDOW+1):i+1]
    obs=[r['x'] for r in wanted]
    return np.stack([obs[0]]*(WINDOW-len(obs))+obs)

def make_rows(g,ply_min=20):
    b=g.board()
    focal=[c for c,k in ((chess.WHITE,'White'),(chess.BLACK,'Black')) if 'tal' in g.headers.get(k,'').split(',')[0].strip().lower().split()]
    if len(focal)!=1: raise ValueError('expected one Tal player')
    moves=list(g.mainline_moves())
    gid=hashlib.sha256(' '.join(m.uci() for m in moves).encode()).hexdigest()
    prefix=hashlib.sha256(' '.join(m.uci() for m in moves[:12]).encode()).hexdigest()
    trajectory={True:[],False:[]}
    for ply,m in enumerate(moves):
        c=b.turn;r0=ring(b,c);p0=pressure_sources(b,c); x=snapshot(b,c)
        cap=b.is_capture(m);chk=b.gives_check(m);legal=b.legal_moves.count()
        fen=' '.join(b.fen().split()[:4])
        b.push(m)
        added=ring(b,c)>r0
        direct=added or pressure_sources(b,c)>p0
        # The next same-player pre-move snapshot includes the opponent reply.
        trajectory[c].append(dict(ply=ply,x=x,fen=fen,start=r0,after=ring(b,c),legal=legal,
                                  labels=(direct,direct and not chk and not cap,cap,chk)))
    out=[]
    for side,entries in trajectory.items():
        for i,r in enumerate(entries):
            if r['ply']<ply_min or r['legal']<2: continue
            y=np.zeros((STEPS,len(NAMES)),dtype=np.float32)
            m=np.zeros_like(y,dtype=bool)
            for k,q in enumerate(entries[i:i+STEPS]):
                y[k,:4]=q['labels'];m[k,:4]=True
                if i+k+1<len(entries):
                    y[k,4]=q['after']>q['start'] and entries[i+k+1]['start']>q['start']
                    m[k,4]=True
            out.append(dict(game=gid,prefix12=prefix,ply=r['ply'],fen=r['fen'],tal=side==focal[0],x=seq_features(entries,i),y=y,mask=m))
    return out,gid

def data(path,max_games,ply_min):
    rr={};ids=[]
    for g in islice(games(path),max_games or None):
        rows,gid=make_rows(g,ply_min)
        if gid in rr: raise ValueError(f'duplicate game {gid}')
        rr[gid]=rows; ids.append(gid)
    return [r for g in rr.values() for r in g],list(rr)

def bundle(rows):
    x=torch.from_numpy(np.stack([r['x'] for r in rows]))
    role=torch.tensor([int(r['tal']) for r in rows])
    y=torch.from_numpy(np.stack([r['y'] for r in rows]))
    mask=torch.from_numpy(np.stack([r['mask'] for r in rows]))
    return x,role,y,mask

def transform(x,mode,seed=SEED):
    if mode=='snapshot': return x[:,-1:].expand_as(x)
    if mode=='shuffled':
        idx=torch.rand((len(x),WINDOW-1),generator=torch.Generator().manual_seed(seed)).argsort(1)
        return torch.cat((x[:,:-1].gather(1,idx[:,:,None].expand(-1,-1,x.shape[-1])),x[:,-1:]),dim=1)
    return x

class Forecast(nn.Module):
    def __init__(self,n,width=24):
        super().__init__()
        self.gru=nn.GRU(n+1,width,batch_first=True)
        self.head=nn.Sequential(nn.LayerNorm(width),nn.Linear(width,STEPS*len(NAMES)))
    def forward(self,x,tal):
        role=tal.float()[:,None,None].expand(len(x),x.shape[1],1)
        out,_=self.gru(torch.cat((x,role),dim=-1))
        return self.head(out[:,-1]).reshape(len(x),STEPS,len(NAMES))

def loss(logit,y,mask):
    return F.binary_cross_entropy_with_logits(logit[mask],y[mask])

def train(data,mode,epochs=8,width=24):
    xt,rt,yt,mt=data
    torch.manual_seed(SEED)
    net=Forecast(xt.shape[-1],width)
    opt=torch.optim.AdamW(net.parameters(),lr=.004,weight_decay=.08)
    x=transform(xt,mode)
    rng=torch.Generator().manual_seed(SEED)
    for _ in range(epochs):
        for ix in torch.randperm(len(x),generator=rng).split(128):
            h=net(x[ix],rt[ix]); err=loss(h,yt[ix],mt[ix])
            opt.zero_grad();err.backward();torch.nn.utils.clip_grad_norm_(net.parameters(),1.);opt.step()
    return net.eval()

def bline(fit,val):
    _,rt,yt,mt=fit
    _,rv,yv,mv=val
    logits=torch.zeros_like(yv)
    for i in (0,1):
        m=mt&(rt[:,None,None]==i)
        prior=((yt*m).sum(0)+1)/(m.sum(0)+2)
        logits[rv==i]=prior.logit()
    return logits

def metrics(logits,y,m,role):
    def one(mask):
        p=logits.sigmoid()
        def cat(h,k):
            s=mask[:,h,k]; n=int(s.sum())
            return dict(n=n,events=int(y[:,h,k][s].sum()),bce=float(loss(logits[:,h,k],y[:,h,k],s)),
                        brier=float((p[:,h,k][s]-y[:,h,k][s]).square().mean())) if n else dict(n=0)
        return dict(n=int(mask.sum()),bce=float(loss(logits,y,mask)),
            brier=float((p[mask]-y[mask]).square().mean()),
            by_horizon={str(h+1):{name:cat(h,k) for k,name in enumerate(NAMES)} for h in range(STEPS)})
    return {'all':one(m),'Tal':one(m&(role[:,None,None]==1)),'opponent':one(m&(role[:,None,None]==0))}

def paired_ci(a,b,y,m,rows,only_tal=False):
    idx=defaultdict(list)
    for i,r in enumerate(rows):
        if not only_tal or r['tal']: idx[r['game']].append(i)
    delta=F.binary_cross_entropy_with_logits(a,y,reduction='none')-F.binary_cross_entropy_with_logits(b,y,reduction='none')
    pairs=np.asarray([(float((delta[ids]*m[ids]).sum()),int(m[ids].sum())) for ids in idx.values()])
    rng=np.random.default_rng(SEED); draw=pairs[rng.integers(len(pairs),size=(3000,len(pairs)))].sum(1)
    return {'n_games':len(pairs),'mean_delta_bce':float(pairs[:,0].sum()/pairs[:,1].sum()),
            'game_bootstrap95':np.quantile(draw[:,0]/draw[:,1],[.025,.975]).tolist()}

def causal_audit(path):
    g=next(games(path))
    moves=list(g.mainline_moves())
    mid=min(len(moves)-2,32)
    if mid<10: raise ValueError('too-short prefix audit fixture')
    h=chess.pgn.Game(headers=g.headers)
    node=h
    for m in moves[:mid]: node=node.add_variation(m)
    full,_=make_rows(g,0); before,_=make_rows(h,0)
    lookup={(r['ply'],r['tal']):r for r in full}
    for r in before:
        o=lookup[r['ply'],r['tal']]
        assert r['fen']==o['fen'] and np.array_equal(r['x'],o['x'])
        assert np.array_equal(r['y'][r['mask']],o['y'][r['mask']])
    if not any((~r['mask']).any() for r in before): raise AssertionError('missing future output not masked')
    return len(before)

def main(a):
    torch.set_num_threads(a.threads)
    a.out.mkdir(exist_ok=True,parents=True)
    T,tg=data(a.fit,a.max_fit,a.min_ply); V,vg=data(a.eval,a.max_eval,a.min_ply)
    if set(tg)&set(vg): raise ValueError('game overlap')
    if a.strict_opening:
        prefix={r['prefix12'] for r in T}
        fen={r['fen'] for r in T}
        V=[r for r in V if r['prefix12'] not in prefix and r['fen'] not in fen]
    if not T or not V: raise ValueError('empty filtered split')
    Tt=bundle(T);Vt=bundle(V); x,r,y,m=Vt
    models={}
    with torch.no_grad(): pp={'role_prior':bline(Tt,Vt)}
    for mode in MODES:
        net=train(Tt,mode,a.epochs)
        models[mode]=net
        with torch.no_grad():
            pp[mode]=net(transform(x,mode),r)
            if mode=='ordered': pp['ordered_role_swapped']=net(x,1-r)
        np.savez_compressed(a.out/f'{mode}.npz',**{k:v.detach().numpy() for k,v in net.state_dict().items()})
    result=dict(causal_prefix_rows_checked=causal_audit(a.fit),seed=SEED,past_own_positions=WINDOW,future_own_turns=STEPS,labels=NAMES,
        data=dict(fit_sha256=sha(a.fit),eval_sha256=sha(a.eval),fit_games=len(tg),eval_games=len({v['game'] for v in V}),
                  fit_rows=len(T),eval_rows=len(V),fit_tal=sum(r0['tal'] for r0 in T),eval_tal=sum(r0['tal'] for r0 in V),
                  strict_12ply_fen=a.strict_opening,roles='same-game Tal and actual opponents, not Elo/equal-position matched'),
        metrics={k:metrics(h,y,m,r) for k,h in pp.items()},
        comparisons={f'ordered_vs_{k}':{part:paired_ci(pp['ordered'],pp[k],y,m,V,part=='Tal') for part in ('all','Tal')} for k in ('snapshot','shuffled','ordered_role_swapped')})
    if a.screen:
        S,sg=data(a.screen,a.max_screen,a.min_ply)
        if set(sg)&(set(tg)|set(vg)): raise ValueError('screen game overlap')
        if a.strict_opening:
            prior=set(r['prefix12'] for r in T+V)
            prior_fen=set(r['fen'] for r in T+V)
            S=[r for r in S if r['prefix12'] not in prior and r['fen'] not in prior_fen]
        St=bundle(S); sx,sr,sy,sm=St
        with torch.no_grad():
            sp={'role_prior':bline(Tt,St),**{mode:net(transform(sx,mode),sr) for mode,net in models.items()}}
            sp['ordered_role_swapped']=models['ordered'](sx,1-sr)
        result['screen']={'sha256':sha(a.screen),'games':len({r['game'] for r in S}),
            'rows':len(S),'tal_rows':sum(r['tal'] for r in S),
            'metrics':{k:metrics(h,sy,sm,sr) for k,h in sp.items()},
            'comparisons':{f'ordered_vs_{k}':{part:paired_ci(sp['ordered'],sp[k],sy,sm,S,part=='Tal') for part in ('all','Tal')} for k in ('snapshot','shuffled','ordered_role_swapped')}}
        print('screen',result['screen']['comparisons'],flush=True)
    (a.out/'report.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
    print({k:{p:round(x['bce'],6) for p,x in v.items()} for k,v in result['metrics'].items()},flush=True)
    print(result['comparisons'],flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('fit','eval','out'): p.add_argument('--'+n,type=Path,required=True)
    p.add_argument('--threads',type=int,default=2);p.add_argument('--max-fit',type=int,default=96)
    p.add_argument('--max-eval',type=int,default=32);p.add_argument('--epochs',type=int,default=8)
    p.add_argument('--screen',type=Path);p.add_argument('--max-screen',type=int,default=64)
    p.add_argument('--min-ply',type=int,default=20);p.add_argument('--strict-opening',action='store_true')
    main(p.parse_args())
