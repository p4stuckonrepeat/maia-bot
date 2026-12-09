"""Offline-only train, development and exploratory screen for native sequence policy."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random

import chess
import chess.pgn
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

WINDOW=5
SELECTION_SEED=85174
SAMPLES={'train':64,'dev':20,'screen':48}
SEEDS=(851,991)
MODES=('single','sequence','worst')
MODEL_SHA='66b21d7882bb3fb9737bc798e709671325838e5469ed6bfcf114b3abbcb48e24'

def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def fen_key(b): return ' '.join(b.fen().split()[:4])
def batch(indices,n):
    for i in range(0,len(indices),n): yield indices[i:i+n]

def windows(path,name,limit):
    rows=[]
    with path.open() as f:
        while g:=chess.pgn.read_game(f):
            if g.errors: raise ValueError(f'PGN parse failed for {path.name}')
            rows.append(g)
            # Screen selection is literally first 48 games, no replacements.
            if name=='screen' and len(rows)==limit: break
    if name!='screen':
        rr=random.Random(f'{SELECTION_SEED}:{name}')
        rr.shuffle(rows)
    out=[]
    for g in rows:
        names=[g.headers[k].split(',')[0].strip().lower() for k in ('White','Black')]
        if names.count('tal')!=1: raise ValueError('Tal side missing or ambiguous')
        tal_side=names[0]=='tal'; history=list(g.mainline_moves())
        gid=hashlib.sha256(' '.join(m.uci() for m in history).encode()).hexdigest()
        prefix=tuple(m.uci() for m in history[:12])
        b=g.board(); own=[]
        for m in history:
            if b.turn==tal_side: own.append((gid,b.ply(),b.copy(stack=True),m.uci(),prefix))
            b.push(m)
        eligible=[i for i in range(len(own)-WINDOW+1) if own[i][1]>=24 and
                  all(r[2].legal_moves.count()>1 for r in own[i:i+WINDOW])]
        if not eligible: continue
        rng=random.Random(f'{SELECTION_SEED}:{gid}')
        at=rng.choice(eligible); out.append(own[at:at+WINDOW])
        if len(out)==limit: break
    if not out: raise ValueError('no eligible complete windows')
    return out

@torch.no_grad()
def extract(dsc,groups,bs):
    from chessds_dsc import PositionInput
    model=dsc.model
    items=[x for group in groups for x in group]
    out=[]
    for j in range(0,len(items),bs):
        mini=items[j:j+bs]
        enc=[dsc._encode(PositionInput(b)) for _,_,b,_,_ in mini]
        tokens=torch.from_numpy(np.stack([e['tokens'] for e in enc]))
        fields={n:torch.tensor([e[n] for e in enc],dtype=torch.float32 if n in ('elo_mover','elo_opp') else torch.int64)
                for n in ('elo_mover','elo_opp','tc','rsys','venue','hist_count')}
        h=model.embed(tokens,model.conditioning(**fields))
        for b in model.blocks[:-1]: h=b(h,model.gab_shared)
        raw=model.policy(model.ln_f(model.blocks[-1](h,model.gab_shared))).float()
        for i,((gid,ply,b,t,_),e) in enumerate(zip(mini,enc,strict=True)):
            moves,idx=zip(*sorted(e['legal_pairs']))
            if set(moves)!={m.uci() for m in b.legal_moves}: raise ValueError('wrong official legal map')
            idx=torch.tensor(idx,dtype=torch.long)
            out.append(dict(h=h[i].clone(),base=raw[i,idx].clone(),idx=idx,y=moves.index(t),moves=moves,game=gid,ply=ply,
                            target=t,fen=b.fen(),action_count=raw.shape[-1]))
        if (j//bs)%5==0:print('cache',j+len(mini),len(items),flush=True)
    return out

def pack(rows):
    mx=max(len(r['idx']) for r in rows)
    def full(data,dtype,value):
        x=torch.full((len(rows),mx),value,dtype=dtype)
        for i,r in enumerate(rows): x[i,:len(r['idx'])]=r[data]
        return x
    ids=full('idx',torch.long,0);base=full('base',torch.float32,float('-inf'))
    return (torch.stack([r['h'] for r in rows]),ids,torch.isfinite(base),base,
            torch.tensor([r['y'] for r in rows],dtype=torch.long))

class FinalSequence(nn.Module):
    def __init__(self,width,rank=4):
        super().__init__()
        self.qa=nn.Parameter(torch.randn(width,rank)/width**.5)
        self.qb=nn.Parameter(torch.zeros(rank,width*3))
        self.oa=nn.Parameter(torch.randn(width,rank)/width**.5)
        self.ob=nn.Parameter(torch.zeros(rank,width))
        self.ctx=nn.Sequential(nn.Linear(width*2,16),nn.Tanh(),nn.Linear(16,2))
        nn.init.zeros_(self.ctx[-1].weight);nn.init.zeros_(self.ctx[-1].bias)
    def gates(self,h,norm):
        n,w=h.shape[0]//WINDOW,h.shape[-1]
        curr=norm(h).mean(1).reshape(n,WINDOW,w)
        prev=(curr.cumsum(1)-curr)/torch.arange(WINDOW,dtype=curr.dtype).clamp_min(1)[None,:,None]
        return (1+.5*self.ctx(torch.cat((curr,prev),-1)).tanh()).reshape(-1,2)
    def forward(self,model,h,idx,legal,use_history=True):
        if len(h)%WINDOW: raise ValueError('complete windows required')
        layer=model.blocks[-1]
        g=self.gates(h,layer.ln1) if use_history else torch.ones((len(h),2))
        b,n,d=h.shape
        u=layer.ln1(h)
        bias=layer.gab(u,model.gab_shared)
        qkv=layer.qkv(u)+g[:,0,None,None]*(u@self.qa@self.qb)
        q,k,v=qkv.reshape(b,n,3,layer.n_heads,layer.head_dim).permute(2,0,3,1,4).unbind(0)
        a=F.scaled_dot_product_attention(q,k,v,attn_mask=bias.to(q.dtype))
        a=a.transpose(1,2).reshape(b,n,d)
        v=h+layer.proj(a)+g[:,1,None,None]*(a@self.oa@self.ob)
        v=v+layer.fc2(F.gelu(layer.fc1(layer.ln2(v))))
        z=model.policy(model.ln_f(v)).float()
        return z.gather(1,idx).masked_fill(~legal,float('-inf'))

def load_candidate(path,model):
    """Strict offline restore against the already verified 150M model."""
    from safetensors import safe_open
    from safetensors.torch import load_file
    with safe_open(path,framework='pt',device='cpu') as src:
        meta=src.metadata()
    if meta is None or meta.get('base_sha256')!=MODEL_SHA or meta.get('mode') not in MODES:
        raise ValueError('incompatible research adapter')
    restored=FinalSequence(model.blocks[-1].ln1.normalized_shape[0])
    restored.load_state_dict(load_file(path,device='cpu'),strict=True)
    return restored.eval()

def targets(score,y,legal):
    rows=torch.arange(len(y))
    lp=score.log_softmax(1)
    nll=-lp[rows,y].reshape(-1,WINDOW)
    # Smooth max negative approximates the strongest legal competitor. This
    # non-separable objective emphasizes jointly correct top ranks, not merely
    # the summed true-move log likelihood (which would equal single-turn CE).
    pos=score[rows,y]
    competitors=(score/0.55).scatter(1,y[:,None],float('-inf'))
    neg=.55*torch.logsumexp(competitors,dim=1)
    correct=(-(neg-pos)/1.1).sigmoid().reshape(-1,WINDOW)
    survival3=correct.unfold(1,3,1).prod(-1).mean()
    survival5=correct.prod(-1).mean()
    seq=1.-(.55*survival3+.45*survival5)
    worst=torch.logsumexp(.8*nll,dim=1).mean()/.8-np.log(WINDOW)/.8
    return nll.mean(),seq,worst,lp

def train(model,ad,pack0,mode,seed,epochs):
    h,idx,m,base,y=pack0
    lp0=base.log_softmax(1).masked_fill(~m,0.)
    prob=base.softmax(1)
    gen=torch.Generator().manual_seed(seed)
    op=torch.optim.AdamW(ad.parameters(),lr=.0015,weight_decay=.08)
    audits=[]
    for e in range(epochs):
        for j,g in enumerate(torch.randperm(len(y)//WINDOW,generator=gen).split(4)):
            i=(g[:,None]*WINDOW+torch.arange(WINDOW)[None,:]).reshape(-1)
            z=ad(model,h[i],idx[i],m[i])
            ce,seq,worst,lp=targets(z,y[i],m[i])
            kl=(prob[i]*(lp0[i]-lp.masked_fill(~m[i],0.))).sum(1).mean()
            extra=.6*seq if mode=='sequence' else .25*(worst-ce) if mode=='worst' else 0.
            p=list(ad.parameters())
            if j==0:
                def vec(loss): return torch.cat([x.reshape(-1) for x in torch.autograd.grad(loss,p,retain_graph=True)])
                u=vec(ce); v=vec(.6*seq if mode!='worst' else .25*(worst-ce))
                audits.append(dict(epoch=e+1,ce_norm=float(u.norm()),extra_norm=float(v.norm()),
                                   cosine=float(F.cosine_similarity(u,v,dim=0)),ce=float(ce.detach()),soft_survival_loss=float(seq.detach())))
            objective=ce+.18*kl+extra
            op.zero_grad();objective.backward();torch.nn.utils.clip_grad_norm_(p,1.);op.step()
    return audits

def metric(score,base,y,legal):
    lp=score.log_softmax(1)
    good=(score.argmax(1)==y).reshape(-1,WINDOW)
    p0=base.softmax(1)
    delta=score.masked_fill(~legal,0)-base.masked_fill(~legal,0)
    cent=(delta-delta.sum(1,keepdim=True)/legal.sum(1,keepdim=True)).masked_fill(~legal,0)
    return dict(n=len(y),nll=float(-lp[range(len(y)),y].mean()),exact=int(good.sum()),
                top3=int((score.topk(3,dim=1).indices==y[:,None]).any(1).sum()),
                triples=[int(good.unfold(1,3,1).all(2).sum()),len(good)*3],
                fives=[int(good.all(1).sum()),len(good)],changed=int((score.argmax(1)!=base.argmax(1)).sum()),
                mean_centered_delta=float(cent.abs().sum()/legal.sum()),
                kl=float((p0*(base.log_softmax(1).masked_fill(~legal,0)-lp.masked_fill(~legal,0))).sum(1).mean()))

def evaluate(model,ad,ds,history=True):
    h,ids,m,base,y=ds
    with torch.no_grad():
        return torch.cat([ad(model,h[i],ids[i],m[i],history) for i in batch(torch.arange(len(h)),20)])

def run(a):
    from server import FrozenPolicy
    from safetensors.torch import save_file
    a.out.mkdir(exist_ok=True,parents=True)
    plan={p:windows(a.data/(p+'.pgn'),p,n) for p,n in SAMPLES.items()}
    game_sets=[{r[0] for group in v for r in group} for v in plan.values()]
    if sum(map(len,game_sets))!=len(set.union(*game_sets)):raise ValueError('split game overlap')
    # Explicit opening screen: same 12-ply or board match in fit/dev makes a
    # game ineligible for the strict score, but paired main results remain.
    train_fen={fen_key(r[2]) for g in plan['train'] for r in g}
    train_p12={r[4] for g in plan['train'] for r in g}
    strict_idx=[i for j,g in enumerate(plan['screen'])
                if all(fen_key(r[2]) not in train_fen and r[4] not in train_p12 for r in g)
                for i in range(j*WINDOW,(j+1)*WINDOW)]
    d=FrozenPolicy(a.assets,a.threads).model
    model=d.model.eval().requires_grad_(False)
    rows={p:extract(d,w,a.batch) for p,w in plan.items()}
    cache={p:pack(v) for p,v in rows.items()}
    ref={p:ds[3] for p,ds in cache.items()}
    report=dict(checkpoint_sha256=MODEL_SHA,source_sha256={p:sha(a.data/(p+'.pgn')) for p in plan},
                sampling='one deterministic contiguous length-five nonforced post-ply-24 window per game, screen first 48 only',
                seeds=list(SEEDS[:a.seeds]),epochs=a.epochs,metrics={},diagnostics={},rows={})
    scores={'frozen':ref}
    for seed in SEEDS[:a.seeds]:
        for mode in MODES if seed==SEEDS[0] else MODES[:2]:
            torch.manual_seed(seed)
            ad=FinalSequence(model.blocks[-1].ln1.normalized_shape[0])
            ds=cache['train']
            with torch.no_grad():
                start=ad(model,ds[0][:WINDOW],ds[1][:WINDOW],ds[2][:WINDOW])
                if not torch.allclose(start[ds[2][:WINDOW]],ds[3][:WINDOW][ds[2][:WINDOW]],atol=2e-5,rtol=0.):
                    raise ValueError('zero adaptation diverges from native reference')
            name=f'{mode}-{seed}'
            report['diagnostics'][name]=train(model,ad,ds,mode,seed,a.epochs)
            scores[name]={p:evaluate(model,ad,v) for p,v in cache.items()}
            if mode=='sequence': scores[name+'-no-state']={p:evaluate(model,ad,v,False) for p,v in cache.items()}
            path=a.out/(name+'.safetensors');save_file({k:v.detach().contiguous() for k,v in ad.state_dict().items()},
                str(path),metadata={'base_sha256':MODEL_SHA,'mode':mode,'seed':str(seed)})
            report['diagnostics'][name]=dict(gradients=report['diagnostics'][name],checkpoint_sha256=sha(path))
            print(name,{p:metric(z,ref[p],cache[p][4],cache[p][2]) for p,z in scores[name].items()},flush=True)
    for p,rs in rows.items():
        report['metrics'][p]={k:metric(sc[p],ref[p],cache[p][4],cache[p][2]) for k,sc in scores.items()}
        if p=='screen' and strict_idx:
            report['metrics']['screen_no_train_exact_position_or_12ply']={k:metric(sc[p][strict_idx],ref[p][strict_idx],
                           cache[p][4][strict_idx],cache[p][2][strict_idx]) for k,sc in scores.items()}
        logp={k:s[p].log_softmax(1)[range(len(rs)),cache[p][4]].tolist() for k,s in scores.items()}
        report['rows'][p]=[{**{k:r[k] for k in ('game','ply','target','fen','moves')},
            'picks':{k:r['moves'][int(s[p][i].argmax())] for k,s in scores.items()},
            'target_logp':{k:v[i] for k,v in logp.items()}} for i,r in enumerate(rs)]
    report['paired_game_bootstrap']=paired_audit(report)
    (a.out/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')

def paired_audit(report):
    """Descriptive game-bootstrap differences for aligned candidate and reference picks."""
    comparisons={}
    rng=np.random.default_rng(SELECTION_SEED)
    for part,rows in report['rows'].items():
        picks=rows[0]['picks']
        y=np.array([r['target'] for r in rows]).reshape(-1,WINDOW)
        bootstrap=rng.integers(len(y),size=(4000,len(y)))
        def rates(arm):
            z=np.array([r['picks'][arm] for r in rows]).reshape(-1,WINDOW)==y
            return np.stack((z.mean(1),np.lib.stride_tricks.sliding_window_view(z,3,axis=1).all(2).mean(1),z.all(1)),1)
        out={}
        for arm in picks:
            if not arm.startswith(('sequence-','worst-')) or arm.endswith('-no-state'): continue
            seed=arm.split('-')[-1]
            for ref in ('frozen','single-'+seed):
                if ref not in picks: continue
                delta=rates(arm)-rates(ref)
                b=delta[bootstrap].mean(1)
                out[f'{arm}_vs_{ref}']={k:{'difference':float(delta[:,j].mean()),
                    'game_bootstrap95':np.quantile(b[:,j],[.025,.975]).tolist()} for j,k in enumerate(('top1','triple','five'))}
        comparisons[part]=out
    return comparisons

def rescore_screen(a):
    """Fixed-only exact-screen restoration; no fit or hyperparameter changes."""
    from server import FrozenPolicy
    p=a.out/'report.json'
    rep=json.loads(p.read_text())
    rows0=rep['rows']['screen']
    path=a.data/'screen.pgn'
    if sha(path)!=rep['source_sha256']['screen']: raise ValueError('screen hash mismatch')
    win=windows(path,'screen',SAMPLES['screen'])
    d=FrozenPolicy(a.assets,a.threads).model
    rows=extract(d,win,a.batch)
    for old,new in zip(rows0,rows,strict=True):
        if any(old[k]!=new[k] for k in ('game','ply','target','fen')): raise ValueError('exact-screen join mismatch')
    ds=pack(rows); model=d.model.eval().requires_grad_(False)
    scores0=rows0[0]['picks']
    names=['frozen']+sorted(k for k in scores0 if k not in ('frozen',) and not k.endswith('-no-state'))
    pred={'frozen':ds[3]}
    for name in names[1:]:
        ck=a.out/(name+'.safetensors')
        if sha(ck)!=rep['diagnostics'][name]['checkpoint_sha256']: raise ValueError('saved adapter differs')
        adapter=load_candidate(ck,model)
        pred[name]=evaluate(model,adapter,ds)
        if name+'-no-state' in scores0: pred[name+'-no-state']=evaluate(model,adapter,ds,False)
    for name,z in pred.items():
        for r,old,pick in zip(rows,rows0,z.argmax(1).tolist(),strict=True):
            if r['moves'][pick]!=old['picks'][name]:raise ValueError('checkpoint scoring differs from frozen initial picks')
        lp=z.log_softmax(1)[range(len(rows)),ds[4]].tolist()
        for r,t in zip(rows0,lp,strict=True):r.setdefault('target_logp',{})[name]=t
    rng=np.random.default_rng(SELECTION_SEED)
    gs=rng.integers(len(win),size=(4000,len(win)))
    paired={}
    for k in pred:
        if k=='frozen':continue
        for ref in ('frozen','single-'+k.split('-')[-1]):
            if ref not in pred or ref==k:continue
            delta=np.array([r['target_logp'][ref]-r['target_logp'][k] for r in rows0]).reshape(-1,WINDOW).mean(1)
            paired[f'{k}_vs_{ref}']={'candidate_minus_ref_nll':float(delta.mean()),
                                     'game_bootstrap95':np.quantile(delta[gs].mean(1),[.025,.975]).tolist()}
    rep['fixed_rescore_nll']=paired
    tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(rep,indent=2,allow_nan=False)+'\n');tmp.replace(p)
    print(paired,flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('data','assets','out'):p.add_argument('--'+n,type=Path,required=True)
    p.add_argument('--threads',type=int,default=2);p.add_argument('--batch',type=int,default=12)
    p.add_argument('--seeds',type=int,choices=(1,2),default=2);p.add_argument('--epochs',type=int,default=2)
    p.add_argument('--rescore',action='store_true')
    a=p.parse_args()
    (rescore_screen if a.rescore else run)(a)
