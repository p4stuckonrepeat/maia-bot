"""Offline bounded counterfactual choice fit. This module has no serving interface."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import torch

MODES=('likelihood','targeted')
SCHEMA=1

def flatten(groups):
    groups=list(groups)
    return groups if not groups or isinstance(groups[0],dict) else [r for g in groups for r in g]

def describe(r):
    cf=torch.as_tensor(r['cf'],dtype=torch.float32,device='cpu')
    f=torch.as_tensor(r['f'],dtype=torch.float32,device='cpu')
    z=torch.as_tensor(r['z'],dtype=torch.float32,device='cpu')
    pick=torch.as_tensor(r['cf_mask'],dtype=torch.bool,device='cpu')
    if z.ndim!=1 or cf.shape!=(len(z),8) or f.shape!=(len(z),7) or pick.shape!=z.shape:
        raise ValueError('unaligned legal rows')
    if not torch.isfinite(cf[pick]).all() or not torch.isfinite(f[pick]).all():
        raise ValueError('nonfinite shortlisted feature')
    cf=torch.where(pick[:,None],cf,0.)
    risk,low,high,dl,dh,pressure,quiet,initiative=cf.T
    shared=torch.minimum(low,high).clamp(0,3)
    worst=torch.maximum(low,high).clamp(0,3)
    resilience=torch.minimum(dl,dh).clamp(0,3)
    delayed=pressure.clamp(0,2)
    raw=cf.clamp(-3,3)
    extra=torch.stack((risk*shared,risk*(1-worst/3),risk*resilience,quiet*delayed,
                       quiet*initiative*delayed,initiative*shared,(high-low).abs().clamp(0,3)),dim=1)
    x=torch.cat((f.clamp(-3,3),raw,extra),dim=1)
    x=torch.where(pick[:,None],x,0.)
    return z,x,pick,cf

def weights_for_pairs(cf,pick,y):
    # Candidate labels are not expert/engine targets. They identify when to add
    # weight to contrasts consistent with the observed historic decision.
    risk,low,high,_,_,pressure,quiet,initiative=cf.T
    both_high=torch.minimum(low,high)
    both_low=torch.maximum(low,high)
    bad=risk.ge(.5) & both_high.ge(.70)
    compensated=risk.ge(.5) & both_low.le(.35)
    safe_stable=risk.lt(.5) & both_low.le(.45)
    preparatory=quiet.ge(.5) & initiative.ge(.5) & pressure.gt(.10) & both_low.le(.45)
    pairs=torch.zeros(len(cf))
    if not pick[y]: return pairs
    if compensated[y] or safe_stable[y]:
        pairs += bad.float()*((both_high-.65)/.75).clamp(.15,1.)
    if preparatory[y] or compensated[y]:
        # A second positive emphasis is learned only when Tal actually chose
        # the viable preparation/exposure; insufficiently stable labels abstain.
        moderate=safe_stable & ~preparatory
        pairs += .45*moderate.float()
    pairs[y]=0.
    return pairs*pick

class CounterfactualFit:
    def __init__(self,mode,cap,center,scale,coef):
        if mode not in MODES or not 0<cap<=1: raise ValueError('invalid model')
        self.mode=mode;self.cap=cap;self.center=center;self.scale=scale;self.coef=coef
    @torch.no_grad()
    def __call__(self,r):
        z,x,pick,cf=describe(r)
        xx=((x-self.center)/self.scale).clamp(-4,4)
        delta=self.cap*torch.tanh((self.coef[0]+xx@self.coef[1:])/self.cap)
        return torch.where(pick,z+delta,z)
    def save(self,path):
        data=dict(schema=SCHEMA,mode=self.mode,cap=self.cap,center=self.center.tolist(),
                  scale=self.scale.tolist(),coef=self.coef.tolist())
        raw=(json.dumps(data,indent=2,allow_nan=False)+'\n').encode()
        Path(path).write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()
    @classmethod
    def load(cls,path):
        data=json.loads(Path(path).read_text())
        if data.pop('schema')!=SCHEMA: raise ValueError('unknown schema')
        return cls(**{k:torch.tensor(x,dtype=torch.float32) if isinstance(x,list) else x for k,x in data.items()})

def fit_model(groups,mode='likelihood',*,cap=.4,ridge=.10,target_weight=.25,steps=40):
    """Same feature map, regularization and cap in both arms; only objective differs."""
    if mode not in MODES or not 0<cap<=1 or not ridge>0 or target_weight<0 or steps<1:
        raise ValueError('invalid fit settings')
    rows=flatten(groups)
    if not rows: raise ValueError('empty training data')
    desc=[describe(r) for r in rows]
    valid=torch.cat([x[m] for _,x,m,_ in desc],dim=0)
    if not len(valid): raise ValueError('no searched moves in training')
    center=valid.mean(0);scale=valid.std(0,unbiased=False).clamp_min(.2)
    max_legal=max(len(z) for z,*_ in desc)
    x=torch.zeros((len(rows),max_legal,len(center)+1))
    base=torch.full((len(rows),max_legal),float('-inf'))
    yy=torch.tensor([r['y'] for r in rows],dtype=torch.int64)
    pair=torch.zeros((len(rows),max_legal))
    for j,(z,f,m,c) in enumerate(desc):
        n=len(z); y=int(yy[j])
        if not 0<=y<n or not torch.isfinite(z[y]): raise ValueError('invalid training target')
        x[j,:n,0]=m
        x[j,:n,1:]=((f-center)/scale).clamp(-4,4)*m[:,None]
        base[j,:n]=z
        pair[j,:n]=weights_for_pairs(c,m,y)
    coeff=torch.nn.Parameter(torch.zeros(x.shape[-1]))
    opt=torch.optim.LBFGS([coeff],max_iter=steps,line_search_fn='strong_wolfe')
    row_no,alt=torch.where(pair>0); pweights=pair[row_no,alt]
    def closure():
        opt.zero_grad()
        score=base+cap*torch.tanh((x@coeff)/cap)
        objective=torch.nn.functional.cross_entropy(score,yy)+ridge*coeff.square().sum()
        if mode=='targeted' and len(row_no):
            contrast=score[row_no,alt]-score[row_no,yy[row_no]]
            objective=objective+target_weight*(torch.nn.functional.softplus(contrast)*pweights).sum()/pweights.sum()
        objective.backward()
        return objective
    opt.step(closure)
    # First coefficient is the shortlist-only calibration intercept.
    return CounterfactualFit(mode,cap,center,scale,coeff.detach())

def smoke():
    import tempfile
    torch.set_num_threads(1)
    b=dict(z=torch.tensor([0.,.05,-.2,0.]),f=torch.zeros(4,7),y=0,
           cf=torch.tensor([[1.,.10,.15,.02,.02,.9,1.,1.],[1.,1.,1.4,.1,.2,0.,0.,0.],
                            [0.,.08,.04,.02,.04,0.,1.,0.],[0.]*8]),cf_mask=torch.tensor([True,True,True,False]))
    rows=[[b.copy(), b.copy()] for _ in range(8)]
    raw=b['z']; fits=[fit_model(rows,m) for m in MODES]
    for model in fits:
        z=model(b)
        assert torch.equal(z[~b['cf_mask']],raw[~b['cf_mask']])
        assert (z-raw).abs().max()<=model.cap+1e-6
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'fit.json'; model.save(p); assert torch.equal(z,CounterfactualFit.load(p)(b))
    assert fits[1](b)[0]-fits[1](b)[1]>fits[0](b)[0]-fits[0](b)[1]
    assert not weights_for_pairs(b['cf'],b['cf_mask'],3).any()
    print('bounded fits, preservation outside shortlist, pairwise target, serialization: pass')

if __name__=='__main__': smoke()
