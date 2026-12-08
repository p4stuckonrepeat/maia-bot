"""Offline self-supervised strategic trajectories; no move-policy or serving."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import random

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

SEED=7413
ARMS=('ordered','snapshot','scrambled')
CONDITIONS=('identity','none','shuffled')
HORIZONS=(1,2,4)

def sha(path):
    with open(path,'rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def get(z,*names):
    return next((z[n] for n in names if n in z),None)

def read(path,global_only=False,drop_era_ratings=False):
    with np.load(path,allow_pickle=False) as z:
        h=get(z,'history_global') if global_only else get(z,'history','x','hist')
        y=get(z,'target','y','future')
        game=get(z,'game','game_id','games')
        identity=get(z,'player','identity','actor')
        m=get(z,'target_mask','mask','future_mask')
        hm=get(z,'history_mask','x_mask')
        c=get(z,'confound','confounds','context')
        st=get(z,'stratum','strata','phase')
        ply=get(z,'ply','plies')
        if any(v is None for v in (h,y,game,identity)): raise ValueError(f'{path.name}: required history, target, game, player')
        if h.ndim!=3 or y.ndim<2 or len(h)!=len(y) or len(h)!=len(game) or len(h)!=len(identity):
            raise ValueError(f'{path.name}: malformed dimensions')
        n,t,d=h.shape
        y=y.reshape(n,len(HORIZONS),-1)
        if m is None: m=np.isfinite(y)
        elif m.size==n*len(HORIZONS): m=np.broadcast_to(m.reshape(n,len(HORIZONS),1),y.shape)
        else: m=m.reshape(y.shape)
        m=m.astype(bool)&np.isfinite(y)
        hm=np.isfinite(h).all(2) if hm is None else hm.astype(bool)
        if hm.shape!=(n,t) or not hm[:,-1].all() or not np.isfinite(h[hm]).all():
            raise ValueError(f'{path.name}: invalid causal history mask')
        if c is None: c=np.zeros((n,0),dtype=np.float32)
        c=c.reshape(n,-1)
        if drop_era_ratings: c=c[:,6:]
        if not np.isfinite(c).all(): raise ValueError(f'{path.name}: confounds must have explicit missing mask')
        if st is None: st=np.repeat('common',n)
        if st.ndim==2:
            st=np.asarray(['/'.join(map(str,row.tolist())) for row in st])
        return dict(x=torch.from_numpy(np.where(hm[:,:,None],h,0.).astype(np.float32)),
                    maskx=torch.from_numpy(hm.copy()), y=torch.from_numpy(np.where(m,y,0.).astype(np.float32)),
                    m=torch.from_numpy(m.copy()), c=torch.from_numpy(c.astype(np.float32)),
                    game=game.astype(str).reshape(-1), actor=identity.astype(str).reshape(-1),
                    ply=np.arange(n) if ply is None else ply.reshape(-1),
                    stratum=st.astype(str).reshape(-1),digest=sha(path))

def whiten(fit,splits):
    mask=fit['maskx']; x=fit['x'][mask]
    xm=x.mean(0); xs=x.std(0,unbiased=False).clamp_min(.10)
    y,m=fit['y'],fit['m']; den=m.sum(0).clamp_min(1)
    ym=(y*m).sum(0)/den
    ys=(((y-ym).square()*m).sum(0)/den).sqrt().clamp_min(.10)
    if fit['c'].shape[1]:
        cm=fit['c'].mean(0); cs=fit['c'].std(0,unbiased=False).clamp_min(.10)
    else: cm=cs=torch.empty(0)
    for s in splits.values():
        s['x']=((s['x']-xm)/xs).clamp(-8,8).masked_fill(~s['maskx'][:,:,None],0)
        s['yn']=((s['y']-ym)/ys).masked_fill(~s['m'],0)
        if len(cm): s['c']=((s['c']-cm)/cs).clamp(-8,8)
    return dict(x_mean=xm,x_scale=xs,y_mean=ym,y_scale=ys,confound_mean=cm,confound_scale=cs)

def transform(x,hmask,arm,seed=SEED):
    if arm=='snapshot':
        return x[:,-1:].expand_as(x),hmask
    if arm=='ordered':
        return x,hmask
    # Scramble valid prior snapshots within a row, never substitute from elsewhere
    # or change the current snapshot, history length, or available phase/identity.
    h=x.clone()
    draws=torch.rand(hmask.shape,generator=torch.Generator().manual_seed(seed))
    for i in range(len(h)):
        valid=torch.where(hmask[i,:-1])[0]
        if len(valid)>1:
            h[i,valid]=x[i,valid[draws[i,valid].argsort()]]
    return h,hmask

class Hierarchy(nn.Module):
    def __init__(self,d,confound,target,width=24,patch=4):
        super().__init__()
        self.patch=patch
        self.local=nn.GRU(d+1,width,batch_first=True)
        self.slow=nn.GRU(width+1,width,batch_first=True)
        self.project=nn.Sequential(nn.Linear(width*2+d,width),nn.GELU(),nn.LayerNorm(width))
        self.base=nn.Sequential(nn.Linear(width+confound,width),nn.GELU(),nn.Linear(width,target))
    def encode(self,x,m):
        n,t,d=x.shape
        pad=(-t)%self.patch
        if pad:
            x=F.pad(x,(0,0,pad,0))
            m=F.pad(m,(pad,0),value=False)
        groups=x.shape[1]//self.patch
        local=torch.cat((x,m.float()[:,:,None]),2).reshape(n*groups,self.patch,d+1)
        local_ans,_=self.local(local)
        counts=m.reshape(n,groups,self.patch).float().mean(-1)
        local_ans=local_ans[:,-1].reshape(n,groups,-1)*counts.gt(0)[:,:,None]
        slow,_=self.slow(torch.cat((local_ans,counts[:,:,None]),2))
        return self.project(torch.cat((slow[:,-1],local_ans[:,-1],x[:,-1]),-1))
    def forward(self,x,m,c):
        return self.base(torch.cat((self.encode(x,m),c),-1))

class PlayerHead(nn.Module):
    def __init__(self,width,confound,nplayers,target,id_dim=8):
        super().__init__()
        self.embed=nn.Embedding(nplayers+1,id_dim,padding_idx=0)
        self.film=nn.Linear(id_dim,width*2,bias=False)
        self.readout=nn.Sequential(nn.Linear(width+confound+id_dim,width),nn.GELU(),nn.Linear(width,target))
    def forward(self,embedding,c,ident):
        p=self.embed(ident)
        scale,bias=self.film(p).chunk(2,-1)
        state=embedding*(1+.4*scale.tanh())+.4*bias.tanh()
        return self.readout(torch.cat((state,c,p),-1))

def shuffled_ids(s):
    # Fixed whole-game/player units, modal confound bucket. Only labels permuted.
    units=defaultdict(list)
    for i,ident in enumerate(s['id'].tolist()): units[(s['game'][i],ident)].append(i)
    strata=defaultdict(list)
    for k,j in units.items():
        major=Counter(s['stratum'][j]).most_common(1)[0][0]
        strata[major].append(k)
    output=s['id'].clone()
    rng=random.Random(SEED)
    for tag,kk in strata.items():
        lab=[x[1] for x in kk]
        rng.shuffle(lab)
        for k,ident in zip(kk,lab,strict=True): output[units[k]]=ident
    return output,sum(int(output[ids[0]])!=key[1] for key,ids in units.items()),len(units)

def weighted_loss(p,s,idx,w=None):
    y=s['yn'][idx].reshape(len(idx),-1)
    m=s['m'][idx].reshape(len(idx),-1)
    loss=F.smooth_l1_loss(p,y,reduction='none')*m
    if w is not None: loss=loss*w[idx,None]
    return loss.sum()/m.sum().clamp_min(1)

def trainloop(model,step,n,epochs,lr=.003,batch=128):
    optimizer=torch.optim.AdamW(model.parameters(),lr=lr,weight_decay=.08)
    rng=torch.Generator().manual_seed(SEED)
    model.train()
    for _ in range(epochs):
        for ix in torch.randperm(n,generator=rng).split(batch):
            objective=step(ix)
            optimizer.zero_grad();objective.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),1.)
            optimizer.step()
    return model.eval()

def pack_repr(model,s,x,mask):
    with torch.no_grad(): return torch.cat([model.encode(x[i:i+256],mask[i:i+256]) for i in range(0,len(x),256)])

def train_arm(splits,arm,width,epochs,head_epochs):
    fit=splits['train']
    torch.manual_seed(SEED)
    target=fit['yn'].shape[1]*fit['yn'].shape[2]
    net=Hierarchy(fit['x'].shape[-1],fit['c'].shape[-1],target,width)
    altered={k:transform(v['x'],v['maskx'],arm,SEED) for k,v in splits.items()}
    xx,xm=altered['train']
    model=trainloop(net,lambda i:weighted_loss(net(xx[i],xm[i],fit['c'][i]),fit,i),len(xx),epochs)
    z={k:pack_repr(model,v,*altered[k]) for k,v in splits.items()}
    shuffled,changed,total=shuffled_ids(fit)
    id_options={'identity':fit['id'],'none':torch.zeros_like(fit['id']),'shuffled':shuffled}
    heads={}
    pred={k:{} for k in splits if k!='train'}
    for mode,ids in id_options.items():
        torch.manual_seed(SEED+1)
        head=PlayerHead(width,fit['c'].shape[1],int(fit['id'].max()),target)
        head=trainloop(head,lambda i:weighted_loss(head(z['train'][i],fit['c'][i],ids[i]),fit,i),len(xx),head_epochs)
        heads[mode]=head
        with torch.no_grad():
            for n in pred:
                s=splits[n]
                pid=s['id'] if mode!='none' else torch.zeros_like(s['id'])
                values=head(z[n],s['c'],pid).reshape(s['y'].shape)
                pred[n][mode]=values
                if mode=='identity':
                    # Report wrong-identity comparison using all alternative known player IDs
                    # on the very same rows, not shuffled evaluation games.
                    if int(fit['id'].max())>1:
                        pred[n]['wrong']=[head(z[n],s['c'],torch.where(pid==0,pid,1+(pid-1+i)%int(fit['id'].max()))).reshape(s['y'].shape)
                                          for i in range(1,int(fit['id'].max()))]
                    pred[n]['identity_zeroed']=head(z[n],s['c'],torch.zeros_like(pid)).reshape(s['y'].shape)
    return model,heads,pred,z,dict(changed_game_actor_units=changed,total_game_actor_units=total)

def metric(errs,m,s):
    def one(mask):
        return dict(cells=int(mask.sum()),mae=float(errs[mask].mean())) if mask.any() else dict(cells=0,mae=None)
    out={'all':one(m),'known_identity':one(m&(s['id']>0)[:,None,None]),
         'unseen_identity':one(m&(s['id']==0)[:,None,None]),
         'horizon':{str(k):float(errs[:,i][m[:,i]].mean()) for i,k in enumerate(HORIZONS) if m[:,i].any()},
         'player':{p:one(m&torch.as_tensor(s['actor']==p)[:,None,None]) for p in sorted(set(s['actor']))}}
    return out

def err(p,y):
    if isinstance(p,list): return torch.stack([(a-y).abs() for a in p]).mean(0)
    return (p-y).abs()

def bootstrap(delta,m,g,seed=SEED):
    groups=defaultdict(list)
    for i,game in enumerate(g): groups[game].append(i)
    pairs=np.asarray([(float((delta[ids]*m[ids]).sum()),int(m[ids].sum())) for ids in groups.values()])
    pairs=pairs[pairs[:,1]>0]
    if not len(pairs): return {}
    rng=np.random.default_rng(seed)
    draws=pairs[rng.integers(len(pairs),size=(2000,len(pairs)))].sum(1)
    return dict(games=len(pairs),delta_mae=float(pairs[:,0].sum()/pairs[:,1].sum()),
                game_bootstrap95=np.quantile(draws[:,0]/draws[:,1],[.025,.975]).tolist())

def player_probe(z,splits):
    ids=splits['train']['id']-1
    n=int(ids.max())+1
    if n<2 or (ids<0).any(): return {}
    result={}
    for mode in ('confound_only','embedding+confound'):
        x={k:torch.cat((v['c'],z[k]),1) if mode=='embedding+confound' else
           torch.cat((v['c'],torch.ones((len(v['id']),1))),1) for k,v in splits.items()}
        torch.manual_seed(SEED+2)
        probe=nn.Linear(x['train'].shape[1],n)
        w=len(ids)/(n*torch.bincount(ids,minlength=n))
        trainloop(probe,lambda i:F.cross_entropy(probe(x['train'][i]),ids[i],weight=w),len(ids),5)
        with torch.no_grad():
            result[mode]={}
            for p in splits:
                if p=='train': continue
                label=splits[p]['id']-1
                match=probe(x[p]).argmax(1)==label
                per={str(i+1):float(match[label==i].float().mean()) for i in range(n) if (label==i).any()}
                result[mode][p]=dict(known_rows=int((label>=0).sum()),per_id_accuracy=per,
                    balanced_accuracy=float(np.mean(list(per.values()))) if per else None)
    return result

def state_geometry(z,splits):
    out={}
    for part,x in z.items():
        labels=splits[part]['actor']
        centered=x-x.mean(0)
        sigma=torch.linalg.svdvals(centered)
        lam=sigma.square()/sigma.square().sum().clamp_min(1e-12)
        names=sorted(set(labels))
        cent=torch.stack([x[torch.as_tensor(labels==p)].mean(0) for p in names])
        cn=F.normalize(cent,dim=-1)
        cosine=cn@cn.T
        out[part]=dict(effective_rank=float(torch.exp(-(lam*lam.clamp_min(1e-12).log()).sum())),
                       mean_feature_std=float(x.std(0,unbiased=False).mean()),
                       centroid_players=names,centroid_cosine=cosine.tolist())
    return out

def run(a):
    torch.set_num_threads(a.threads)
    splits={p:read(getattr(a,p),a.global_only,getattr(a,'drop_era_ratings',False)) for p in ('train','dev','screen') if getattr(a,p) is not None}
    gg=[set(v['game']) for v in splits.values()]
    if sum(map(len,gg))!=len(set.union(*gg)): raise ValueError('game overlap across model partitions')
    vocab={j:i+1 for i,j in enumerate(sorted(set(splits['train']['actor'])- {''}))}
    for v in splits.values(): v['id']=torch.tensor([vocab.get(j,0) for j in v['actor']],dtype=torch.long)
    moments=whiten(splits['train'],splits)
    a.out.mkdir(exist_ok=True,parents=True)
    rep=dict(seed=SEED,train_epochs=a.epochs,head_epochs=a.head_epochs,width=a.width,vocab=vocab,
        accuracy_metric='train-standardized masked future absolute error; lower is better',
        global_only=a.global_only,drop_era_ratings=getattr(a,'drop_era_ratings',False),
        data={k:dict(rows=len(v['y']),games=len(set(v['game'])),sha256=v['digest'],known=int((v['id']>0).sum()),
                     player_counts=dict(Counter(v['actor'])),horizons_valid_cells=v['m'].sum((0,2)).tolist()) for k,v in splits.items()},
        analyses={})
    fit=splits['train']
    torch.manual_seed(SEED)
    cin=fit['c'].shape[1]
    cf=nn.Sequential(nn.Linear(cin,a.width),nn.GELU(),nn.Linear(a.width,fit['yn'].shape[1]*fit['yn'].shape[2]))
    cf=trainloop(cf,lambda i:weighted_loss(cf(fit['c'][i]),fit,i),len(fit['c']),a.epochs+a.head_epochs)
    with torch.no_grad():
        rep['confound_only_forecast']={p:metric(err(cf(s['c']).reshape(s['y'].shape),s['yn']),s['m'],s)
                                      for p,s in splits.items() if p!='train'}
    ee={}
    for arm in ARMS:
        m,heads,pred,z,sc=train_arm(splits,arm,a.width,a.epochs,a.head_epochs)
        ee[arm]={}
        rep['analyses'][arm]={'shuffling':sc,'scores':{},'linear_player_probe':player_probe(z,splits),'state_geometry':state_geometry(z,splits)}
        for partition,ps in pred.items():
            s=splits[partition]; ma=s['m']
            ee[arm][partition]={k:err(v,s['yn']) for k,v in ps.items()}
            scores={k:metric(e,ma,s) for k,e in ee[arm][partition].items()}
            x=ee[arm][partition]['identity']; known=ma&(s['id']>0)[:,None,None]
            scores['contrasts']={k:bootstrap(x-e,known,s['game']) for k,e in ee[arm][partition].items() if k!='identity'}
            scores['contrasts_by_player']={actor:{k:bootstrap(x-e,known&torch.as_tensor(s['actor']==actor)[:,None,None],s['game'])
                for k,e in ee[arm][partition].items() if k in ('none','wrong','shuffled')}
                for actor in sorted(set(s['actor']))}
            rep['analyses'][arm]['scores'][partition]=scores
        arrays={f'encoder::{k}':v.detach().numpy() for k,v in m.state_dict().items()}
        arrays.update({f'{n}::{k}':v.detach().numpy() for n,h in heads.items() for k,v in h.state_dict().items()})
        arrays.update({f'norm::{k}':v.numpy() for k,v in moments.items()})
        np.savez_compressed(a.out/f'{arm}.npz',**arrays)
        for part,v in splits.items():
            np.savez_compressed(a.out/f'{arm}.{part}.representation.npz',embedding=z[part].numpy(),
                game=v['game'],player=v['actor'],ply=v['ply'],stratum=v['stratum'],source_sha256=v['digest'])
        print(arm,{p:{n:round(x['all']['mae'],5) for n,x in dat.items() if not n.startswith('contrasts')}
               for p,dat in rep['analyses'][arm]['scores'].items()},flush=True)
    rep['hierarchy_contrasts']={}
    for p,s in splits.items():
        if p=='train': continue
        rep['hierarchy_contrasts'][p]={f'ordered_vs_{arm}:{mode}':bootstrap(
            ee['ordered'][p][mode]-ee[arm][p][mode],s['m'],s['game']) for arm in ('snapshot','scrambled') for mode in ('none','identity')}
    (a.out/'report.json').write_text(json.dumps(rep,indent=2,allow_nan=False)+'\n')

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    for n in ('train','dev','out'): a.add_argument('--'+n,type=Path,required=True)
    a.add_argument('--screen',type=Path);a.add_argument('--threads',type=int,default=2)
    a.add_argument('--epochs',type=int,default=6);a.add_argument('--head-epochs',type=int,default=5)
    a.add_argument('--width',type=int,default=24);a.add_argument('--global-only',action='store_true');a.add_argument('--drop-era-ratings',action='store_true')
    run(a.parse_args())
