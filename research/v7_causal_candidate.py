"""Offline-only bounded historical next-move imitation; no engine or network."""
from __future__ import annotations
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import random

import torch

MODES=('position','history','shuffled')
HIST_DIM=27
CTX_DIM=8

def flat(rows):
    rows=list(rows)
    return rows if not rows or isinstance(rows[0],dict) else [r for game in rows for r in game]

def as_vector(x,dim):
    x=torch.as_tensor(x,dtype=torch.float32,device='cpu').reshape(-1)
    if x.numel()!=dim or not torch.isfinite(x).all():
        raise ValueError(f'expected {dim} finite values')
    return x

def expand_position(x):
    # Fixed nonlinear matched-width comparator, fitted on current-board inputs only.
    generator=torch.Generator().manual_seed(7129)
    weight=torch.randn(CTX_DIM,HIST_DIM,generator=generator)/CTX_DIM**.5
    phase=torch.rand(HIST_DIM,generator=generator)*6.283185307179586
    return (x.clamp(-4,4)@weight+phase).cos()

def donors(rows,seed):
    """Train-only phase/check matched label-relation negative control."""
    buckets=defaultdict(list)
    for i,r in enumerate(rows):
        buckets[(r['phase'],bool(r['forced']))].append(i)
    rng=random.Random(seed)
    answer=[None]*len(rows)
    for ids in buckets.values():
        counts=Counter(rows[i]['game'] for i in ids)
        for i in ids:
            own=rows[i]['game']
            if counts[own]==len(ids): continue
            if counts[own]>len(ids)//2:
                answer[i]=rng.choice([j for j in ids if rows[j]['game']!=own])
                continue
            while rows[j:=rng.choice(ids)]['game']==own: pass
            answer[i]=j
    return answer

class Candidate:
    def __init__(self,mode,center,scale,extra_center,extra_scale,weights,cap):
        if mode not in MODES or not 0<cap<=1: raise ValueError('invalid configuration')
        self.mode=mode;self.center=center;self.scale=scale
        self.extra_center=extra_center;self.extra_scale=extra_scale;self.weights=weights;self.cap=cap
    def context(self,r):
        cx=((as_vector(r['ctx'],CTX_DIM)-self.center)/self.scale).clamp(-4,4)
        if self.mode=='position': extra=expand_position(cx)
        else: extra=as_vector(r['hist'],HIST_DIM)
        ex=((extra-self.extra_center)/self.extra_scale).clamp(-4,4)
        return torch.cat((torch.ones(1),cx,ex))
    @torch.no_grad()
    def __call__(self,r):
        z=torch.as_tensor(r['z'],dtype=torch.float32,device='cpu')
        f=torch.as_tensor(r['f'],dtype=torch.float32,device='cpu')
        mask=torch.as_tensor(r['mask'],dtype=torch.float32,device='cpu')
        coeff=(self.context(r)@self.weights)*mask
        delta=(f-f.mean(0))@coeff
        return z+self.cap*torch.tanh(delta/self.cap)
    def save(self,p):
        get=lambda x:x.tolist()
        payload=dict(schema=1,mode=self.mode,center=get(self.center),scale=get(self.scale),
                     extra_center=get(self.extra_center),extra_scale=get(self.extra_scale),weights=get(self.weights),cap=self.cap)
        Path(p).write_text(json.dumps(payload,allow_nan=False,indent=2)+'\n')
        return hashlib.sha256(Path(p).read_bytes()).hexdigest()
    @classmethod
    def load(cls,p):
        payload=json.loads(Path(p).read_text())
        if payload.pop('schema')!=1: raise ValueError('unknown schema')
        return cls(**{k:torch.tensor(x,dtype=torch.float32) if isinstance(x,list) else x for k,x in payload.items()})

def fit_candidate(train_rows,mode='history',ridge=.08,cap=.5,steps=32,seed=7129,pair_weight=0.):
    """Fit on train only (flat list or list of game lists); no checkpoint/selection leakage."""
    if mode not in MODES or not 0<cap<=1 or not ridge>0 or steps<1 or not 0<=pair_weight<=1:
        raise ValueError('invalid settings')
    rows=flat(train_rows)
    if not rows: raise ValueError('empty training data')
    current=torch.stack([as_vector(r['ctx'],CTX_DIM) for r in rows])
    center=current.mean(0);scale=current.std(0,unbiased=False).clamp_min(.15)
    current=((current-center)/scale).clamp(-4,4)
    if mode=='position': extra=expand_position(current)
    else:
        all_history=torch.stack([as_vector(r['hist'],HIST_DIM) for r in rows])
        extra=all_history if mode=='history' else torch.stack([all_history[j] if j is not None else all_history.mean(0) for j in donors(rows,seed)])
    extra_center=extra.mean(0);extra_scale=extra.std(0,unbiased=False).clamp_min(.15)
    extra=((extra-extra_center)/extra_scale).clamp(-4,4)
    x=torch.cat((torch.ones(len(rows),1),current,extra),dim=1)
    dim=len(rows[0]['mask']); mx=max(len(r['z']) for r in rows)
    f=torch.zeros((len(rows),mx,dim))
    z=torch.full((len(rows),mx),float('-inf'))
    y=torch.tensor([r['y'] for r in rows],dtype=torch.int64)
    for i,r in enumerate(rows):
        b=torch.as_tensor(r['f'],dtype=torch.float32)
        f[i,:len(b)]=(b-b.mean(0))*torch.as_tensor(r['mask'])
        z[i,:len(b)]=r['z']
    if not torch.isfinite(z[torch.arange(len(rows)),y]).all(): raise ValueError('invalid target')
    # Same-position hard negatives. Balance pro/anti-pressure directions so
    # this objective cannot improve merely by recommending more attacks.
    pools=defaultdict(list)
    if pair_weight:
        for i,r in enumerate(rows):
            j=int(z[i].argmax()); k=int(y[i])
            if r["phase"]!="middlegame" or r["forced"] or j==k: continue
            for motif in (2,3,4):  # pressure, quiet pressure, moved-piece exposure
                diff=float(f[i,k,motif]-f[i,j,motif])
                if diff: pools[motif,int(diff>0)].append((i,k,j))
    pair_sets=[]
    for motif in (2,3,4):
        if all(len(pools[motif,d])>=8 for d in (0,1)):
            pair_sets.extend(torch.tensor(pools[motif,d],dtype=torch.long).T for d in (0,1))
    weights=torch.nn.Parameter(torch.zeros((x.shape[1],dim)))
    opt=torch.optim.LBFGS([weights],max_iter=steps,line_search_fn='strong_wolfe')
    def closure():
        opt.zero_grad()
        delta=torch.bmm(f,(x@weights).unsqueeze(-1)).squeeze(-1)
        logits=z+cap*torch.tanh(delta/cap)
        nll=torch.nn.functional.cross_entropy(logits,y)
        pair=torch.stack([torch.nn.functional.softplus(logits[i,j]-logits[i,k]).mean()
                          for i,k,j in pair_sets]).mean() if pair_sets else nll*0.
        loss=nll+ridge*weights.square().sum()+pair_weight*pair
        loss.backward()
        return loss
    opt.step(closure)
    return Candidate(mode,center,scale,extra_center,extra_scale,weights.detach(),cap)

def smoke():
    import tempfile
    torch.set_num_threads(1)
    g=torch.Generator().manual_seed(23)
    rows=[]
    for game in range(8):
        for i in range(5):
            h=torch.randn(HIST_DIM,generator=g)
            rows.append(dict(hist=h,ctx=torch.randn(CTX_DIM,generator=g),z=torch.zeros(2),
                f=torch.tensor([[0.],[1.]]),y=int(h[0]>0),mask=torch.tensor([True]),
                phase='middlegame',forced=False,game=game))
    seen=[i for i in range(len(rows)) if donors(rows,23)[i] is not None]
    assert all(rows[i]['game']!=rows[donors(rows,23)[i]]['game'] for i in seen)
    for mode in MODES:
        model=fit_candidate(rows[:30],mode)
        assert model.weights.shape==(36,1)
        assert max(float((model(r)-r['z']).abs().max()) for r in rows[30:])<=model.cap+1e-6
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'candidate.json'; model.save(p)
            assert all(torch.equal(model(r),Candidate.load(p)(r)) for r in rows[30:])
    print('matched-width fit, different-game shuffle, bounds, JSON round-trip: pass')

if __name__=='__main__': smoke()
