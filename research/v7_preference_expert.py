"""Offline-only independent neural preference expert and calibrated mixture."""

from __future__ import annotations
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import random

import torch
from torch import nn
from torch.nn import functional as F

SCHEMA=1
MODES=('tal','contrastive')
ALPHAS=(0.,.05,.10,.20,.30)

def rows_grouped(groups):
    gg=list(groups)
    if not gg: return []
    out=defaultdict(list)
    if isinstance(gg[0],dict): gg=[gg]
    for i,group in enumerate(gg):
        for r in group: out[r.get('game',i)].append(r)
    return list(out.values())

def inputs(r,action_dim):
    f=torch.as_tensor(r['f'],dtype=torch.float32,device='cpu')
    a=torch.as_tensor(r['action'],dtype=torch.float32,device='cpu')
    x=torch.as_tensor(r['ctx'],dtype=torch.float32,device='cpu').reshape(-1)
    z=torch.as_tensor(r['z'],dtype=torch.float32,device='cpu')
    if z.ndim!=1 or not z.numel() or f.shape!=(z.numel(),7) or a.shape!=(z.numel(),action_dim) or x.shape!=(8,):
        raise ValueError('invalid candidate/context alignment')
    if not torch.isfinite(x).all() or not torch.isfinite(f).all() or not torch.isfinite(a).all() or not torch.isfinite(z).any() or torch.isnan(z).any() or torch.isposinf(z).any():
        raise ValueError('invalid expert input')
    return torch.cat((f,a),dim=1),x,z

class Network(nn.Module):
    def __init__(self,action_dim,width):
        super().__init__()
        self.action_enc=nn.Sequential(nn.Linear(action_dim+7,width),nn.GELU(),nn.Linear(width,width))
        self.state_enc=nn.Sequential(nn.Linear(8,width),nn.GELU(),nn.Linear(width,width))
        self.join=nn.Sequential(nn.Linear(width*3,width),nn.GELU(),nn.Linear(width,2))
    def forward(self,a,x):
        k=self.action_enc(a)
        q=self.state_enc(x)[:,None,:].expand_as(k)
        return self.join(torch.cat((k,q,k*q),dim=-1)).transpose(1,2)

class PreferenceExpert:
    def __init__(self,network,mode,action_dim,width,action_center,action_scale,ctx_center,ctx_scale,alpha=0.,calibration=None):
        self.network=network.eval();self.mode=mode;self.action_dim=action_dim;self.width=width
        self.ac=action_center;self.as_=action_scale;self.cc=ctx_center;self.cs=ctx_scale
        self.alpha=alpha;self.calibration=calibration or {}
    def normalized(self,actions,ctx):
        return ((actions-self.ac)/self.as_).clamp(-5,5),((ctx-self.cc)/self.cs).clamp(-5,5)
    @torch.no_grad()
    def posterior(self,r,player=True):
        """Return independent expert, confidence gate, and full legal mixture."""
        ax,c,z=inputs(r,self.action_dim)
        base=z.softmax(0)
        a,c0=self.normalized(ax,c)
        both=self.network(a[None],c0[None])[0].softmax(-1)
        head=int(bool(player)) if self.mode=='contrastive' else 1
        p=both[head]
        if len(p)<2: return {'expert':p,'prior':base,'mixed':base,'gate':0.,'support':0.}
        # Epistemic abstention: out-of-range or largely unsupported input,
        # high-confidence base, or nearly uniform/indistinct expert posterior.
        ctx_z=((c-self.cc)/self.cs).abs()
        act_z=((ax-self.ac)/self.as_).abs()
        root_covered=float((act_z.lt(5.).float().mean(1)>=.90).float().mean())
        if 'cf_mask' in r and r['cf_mask'] is not None:
            mask=torch.as_tensor(r['cf_mask'],dtype=torch.bool)
            if mask.shape!=z.shape: raise ValueError('invalid support mask shape')
            # Compared candidates must include both highest-probability choices.
            root_covered*=float(mask[p.argmax()] and mask[base.argmax()])
        nonuniform=1.-float(-(p*p.clamp_min(1e-12).log()).sum())/float(torch.log(torch.tensor(len(p))))
        distinct=float((both[0]-both[1]).abs().sum()/2)
        top=float(base.max())
        gate=0.
        if (float(ctx_z.max())<4 and root_covered>=.70 and top<.80 and nonuniform>.025 and
            (self.mode=='tal' or distinct>.02)):
            gate=root_covered*min(1.,(.8-top)/.35)*min(1.,nonuniform/.15)
            if self.mode=='contrastive': gate*=min(1.,distinct/.12)
        mixture=(1-self.alpha*gate)*base+self.alpha*gate*p
        return {'expert':p,'prior':base,'mixed':mixture,'gate':self.alpha*gate,'support':gate}
    @torch.no_grad()
    def __call__(self,r):
        original=torch.as_tensor(r['z'],dtype=torch.float32,device='cpu')
        if self.alpha==0.: return original
        try: answer=self.posterior(r)
        except (ValueError,TypeError,KeyError): return original
        if not answer['gate']: return original
        return answer['mixed'].clamp_min(1e-40).log()
    def save(self,path):
        data=dict(schema=SCHEMA,mode=self.mode,action_dim=self.action_dim,width=self.width,
                  action_center=self.ac.tolist(),action_scale=self.as_.tolist(),
                  ctx_center=self.cc.tolist(),ctx_scale=self.cs.tolist(),alpha=self.alpha,calibration=self.calibration,
                  net={k:v.tolist() for k,v in self.network.state_dict().items()})
        raw=(json.dumps(data,indent=2,allow_nan=False)+'\n').encode()
        Path(path).write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()
    @classmethod
    def load(cls,path):
        data=json.loads(Path(path).read_text())
        if data.pop('schema')!=SCHEMA: raise ValueError('unknown schema')
        network=Network(data['action_dim'],data['width'])
        network.load_state_dict({k:torch.tensor(x,dtype=torch.float32) for k,x in data.pop('net').items()},strict=True)
        return cls(network,**{k:torch.tensor(v,dtype=torch.float32) if isinstance(v,list) else v for k,v in data.items()})

def fit_model(groups,mode='tal',*,seed=1704,width=24,epochs=8,lr=.003,batch_size=48,contrast_weight=.08,pair_weight=0.):
    """Fit action scorer and gate using only supplied whole-game training groups."""
    if mode not in MODES or width<4 or epochs<1 or lr<=0. or batch_size<1 or contrast_weight<0. or pair_weight<0.:
        raise ValueError('invalid settings')
    whole=rows_grouped(groups)
    if not whole: raise ValueError('empty training data')
    rng=random.Random(seed);rng.shuffle(whole)
    ncal=max(1,len(whole)//5) if len(whole)>=5 else 0
    use=[r for g in whole[ncal:] for r in g if mode=='contrastive' or r.get('player',True)]
    cal=[r for g in whole[:ncal] for r in g if r.get('player',True)]
    if not use or (mode=='contrastive' and len({bool(r['player']) for r in use})!=2):
        raise ValueError('fit split requires appropriate historical player labels')
    action_dim=torch.as_tensor(use[0]['action']).shape[-1]
    obs=[inputs(r,action_dim)[:2] for r in use]
    ax=torch.cat([a for a,_ in obs]);cx=torch.stack([c for _,c in obs])
    mean=lambda t:t.mean(0)
    scale=lambda t:t.std(0,unbiased=False).clamp_min(.15)
    with torch.random.fork_rng():
        torch.manual_seed(seed)
        network=Network(action_dim,width)
    model=PreferenceExpert(network,mode,action_dim,width,mean(ax),scale(ax),mean(cx),scale(cx))
    network.train()
    optimizer=torch.optim.AdamW(network.parameters(),lr=lr,weight_decay=.08)
    normalized=[model.normalized(a,c) for a,c in obs]
    targets=torch.as_tensor([r['y'] for r in use],dtype=torch.long)
    vetted=[]
    for i,r in enumerate(use):
        n=len(obs[i][0])
        if not 0<=targets[i]<n: raise ValueError('invalid historical target')
        pairs=[]
        if pair_weight and r.get('player',True):
            for a,b,w in r.get('vetted_pairs',()):
                a,b,w=int(a),int(b),float(w)
                if a!=int(targets[i]) or not 0<=b<n or b==a or not 0<w<=1:
                    raise ValueError('invalid vetted pair, require historical Tal preferred')
                pairs.append((a,b,w))
        vetted.append(pairs)
    labels=torch.tensor([int(bool(r.get('player',True))) for r in use],dtype=torch.long)
    if mode=='contrastive':
        counts=torch.bincount(labels,minlength=2).float()
        class_w=len(labels)/(2*counts)
    else: class_w=torch.ones(2)
    order=list(range(len(use)))
    for _ in range(epochs):
        rng.shuffle(order)
        for start in range(0,len(order),batch_size):
            ids=order[start:start+batch_size]
            selected=[normalized[i] for i in ids]
            mx=max(len(a) for a,c in selected)
            ba=torch.zeros((len(ids),mx,action_dim+7))
            valid=torch.zeros((len(ids),mx),dtype=torch.bool)
            for i,(a,_) in enumerate(selected):
                ba[i,:len(a)]=a
                valid[i,:len(a)]=True
            scores=network(ba,torch.stack([c for _,c in selected]))
            lps=scores.masked_fill(~valid[:,None,:],float('-inf')).log_softmax(-1)
            lab=labels[ids]; yy=targets[ids]
            loss_i=-lps[range(len(ids)),lab,yy]
            if mode=='contrastive':
                wrong=lps[range(len(ids)),1-lab,yy]
                loss_i=loss_i+contrast_weight*F.softplus(.10+wrong+lps[range(len(ids)),lab,yy].neg())
            loss=(loss_i*class_w[lab]).mean()
            if pair_weight:
                pairs=[(j,a,b,w) for j,i in enumerate(ids) for a,b,w in vetted[i]]
                if pairs:
                    j,a,b,w=zip(*pairs)
                    weight=torch.tensor(w)
                    prefer=scores[list(j),1,list(a)]-scores[list(j),1,list(b)]
                    loss=loss+pair_weight*(F.softplus(-prefer)*weight).sum()/weight.sum()
            optimizer.zero_grad(); loss.backward()
            torch.nn.utils.clip_grad_norm_(network.parameters(),2.)
            optimizer.step()
    network.eval()
    if cal:
        sums={alpha:0. for alpha in ALPHAS}; supported=0
        for r in cal:
            pp=model.posterior(r)
            target=int(r['y']); bg=float(pp['prior'][target]); ep=float(pp['expert'][target])
            gate=pp['support']; supported+=gate>0
            for alpha in ALPHAS:
                weight=alpha*gate
                sums[alpha]+=-float(torch.tensor(max(1e-40,(1-weight)*bg+weight*ep)).log())
        nll={alpha:x/len(cal) for alpha,x in sums.items()}
        best=min(ALPHAS,key=lambda alpha:(nll[alpha],alpha))
        # Fixed conservative improvement threshold on train-only gate calibration.
        if nll[0.]-nll[best]<.001: best=0.
        model.alpha=best
        model.calibration={'groups_fit':len(whole)-ncal,'groups_calibration':ncal,'rows_fit':len(use),
                           'rows_calibration':len(cal),'rows_supported':supported,'nll':{str(k):v for k,v in nll.items()}}
    else: model.calibration={'groups_fit':len(whole),'groups_calibration':0,'rows_fit':len(use),'rows_calibration':0}
    model.calibration.update(seed=seed,width=width,epochs=epochs,batch_size=batch_size,lr=lr,contrast_weight=contrast_weight,pair_weight=pair_weight,vetted_pairs_fit=sum(map(len,vetted)))
    return model

def smoke():
    import tempfile
    torch.set_num_threads(1)
    g=torch.Generator().manual_seed(15)
    rows=[]
    for game in range(12):
        rr=[]
        for _ in range(5):
            p=(_%2==0)
            a=torch.randn(6,5,generator=g)
            x=torch.zeros(8)
            rr.append(dict(f=torch.zeros(6,7),action=a,ctx=x,z=torch.zeros(6),y=int((a[:,0]*((1 if p else -1))).argmax()),game=game,player=p))
        rows.append(rr)
    for mode in MODES:
        m=fit_model(rows,mode)
        assert m.calibration['groups_fit']+m.calibration['groups_calibration']==len(rows)
        r=rows[0][0]; pp=m.posterior(r)
        assert abs(float(pp['expert'].sum())-1)<1e-6 and abs(float(pp['mixed'].sum())-1)<1e-6
        m.alpha=.1
        pp=m.posterior(r)
        assert torch.allclose(pp['mixed'],(1-pp['gate'])*pp['prior']+pp['gate']*pp['expert'])
        assert torch.equal(m({**r,'ctx':torch.ones(8)*100}),r['z'])
        assert torch.equal(m({**r,'cf_mask':torch.zeros(6,dtype=torch.bool)}),r['z'])
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'fit.json'; m.save(p); q=PreferenceExpert.load(p); assert torch.equal(m(r),q(r))
    print('independent neural expert, group calibration, probability mixture, abstention, save/load: pass')

if __name__=='__main__': smoke()
