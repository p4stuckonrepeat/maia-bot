"""Offline selectively adapted native policy projections (query/key)."""
from __future__ import annotations
import argparse
import copy
import hashlib
import json
from pathlib import Path
import random

import chess
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

SEED=9107
BUDGET={'fit':(48,4),'dev':(16,5),'screen':(20,5)}

class Native(nn.Module):
    def __init__(self,width,policy_width,rank=4):
        super().__init__()
        self.rank=rank
        self.q_a=nn.Parameter(torch.randn(width,rank)/width**.5)
        self.k_a=nn.Parameter(torch.randn(width,rank)/width**.5)
        self.q_b=nn.Parameter(torch.zeros(rank,policy_width))
        self.k_b=nn.Parameter(torch.zeros(rank,policy_width))
    def forward(self,policy,h,indices,legal):
        q=policy.q(h)+h@self.q_a@self.q_b
        k=policy.k(h)+h@self.k_a@self.k_b
        # Identical native move indexing and underpromotion offsets.
        from chessds_dsc.model import N_MOVES
        promo=policy.promo(k)*policy.last_rank.to(k.dtype)
        offset=promo.unsqueeze(1)*policy.promo_pairs.to(k.dtype)
        b=(q@k.transpose(1,2)*policy.scale).unsqueeze(-1)
        full=torch.cat((b,b+offset),dim=-1).reshape(len(h),N_MOVES).float()
        return full.gather(1,indices).masked_fill(~legal,float('-inf'))

def pack(records):
    mx=max(len(g['idx']) for g in records)
    ids=torch.zeros((len(records),mx),dtype=torch.long)
    bas=torch.full((len(records),mx),float('-inf'))
    v6=bas.clone()
    legal=torch.zeros(ids.shape,dtype=torch.bool)
    for i,r in enumerate(records):
        n=len(r['idx']); ids[i,:n]=r['idx']; legal[i,:n]=True
        bas[i,:n]=r['base']; v6[i,:n]=r['v6']
    return torch.stack([r['h'] for r in records]),ids,legal,bas,v6,torch.tensor([r['y'] for r in records])

def windows(path,name):
    from research.unseen_benchmark import key, read_games, side_for
    n,length=BUDGET[name]
    games=list(read_games(path))
    rng=random.Random(f'{SEED}:{name}')
    ix=list(range(len(games)));rng.shuffle(ix)
    out=[]
    for i in ix:
        g=games[i];gkey=key(g); gid=hashlib.sha256(' '.join(gkey).encode()).hexdigest()
        b=g.board(); side=side_for(g,'Tal'); eligible=[]
        for ply,m in enumerate(g.mainline_moves()):
            if b.turn==side:
                eligible.append((ply,b.copy(stack=True),m.uci()))
            b.push(m)
        starts=[j for j in range(len(eligible)-length+1) if 20<=eligible[j][0]<=72 and len(eligible[j][1].piece_map())>=14]
        if not starts: continue
        st=rng.choice(starts)
        out.extend((gid,*r) for r in eligible[st:st+length])
        if len(out)==n*length: break
    if len(out)!=n*length: raise RuntimeError(f'insufficient complete windows {name}')
    return out

@torch.no_grad()
def cache(ref,bare,items,batch):
    from chessds_dsc import PositionInput
    dsc=ref.model; net=dsc.model
    output=[]
    for j in range(0,len(items),batch):
        mini=items[j:j+batch]
        enc=[dsc._encode(PositionInput(b)) for _,_,b,_ in mini]
        tokens=torch.from_numpy(np.stack([e['tokens'] for e in enc]))
        fields={n:torch.tensor([e[n] for e in enc],dtype=torch.float32 if n in ('elo_mover','elo_opp') else torch.int64)
                for n in ('elo_mover','elo_opp','tc','rsys','venue','hist_count')}
        h=net.embed(tokens,net.conditioning(**fields))
        for b in net.blocks[:-len(bare)]: h=b(h,net.gab_shared)
        base=v6=h
        for b in bare: base=b(base,net.gab_shared)
        for b in net.blocks[-len(bare):]: v6=b(v6,net.gab_shared)
        base=net.ln_f(base); v6=net.ln_f(v6)
        zp=net.policy(base).float(); za=net.policy(v6).float()
        for i,((gid,ply,b,target),e) in enumerate(zip(mini,enc,strict=True)):
            moves,idx=zip(*sorted(e['legal_pairs']))
            if set(moves)!={m.uci() for m in b.legal_moves}: raise ValueError('incorrect native move mapping')
            idx=torch.tensor(idx,dtype=torch.long)
            output.append(dict(game=gid,ply=ply,h=base[i].clone(),idx=idx,y=moves.index(target),moves=moves,
                               base=zp[i,idx].clone(),v6=za[i,idx].clone(),target=target))
        if (j//batch)%4==0: print('cached',j+len(mini),len(items),flush=True)
    return output

def fit(model,policy,packed,*,adaptive,lr=.002,epochs=3):
    h,idx,legal,base,_,y=packed
    lp0=base.log_softmax(1)
    p0=lp0.exp()
    conf=p0.max(1).values
    rng=torch.Generator().manual_seed(SEED)
    optimizer=torch.optim.AdamW(model.parameters(),lr=lr,weight_decay=.08)
    for _ in range(epochs):
        for st in torch.randperm(len(y),generator=rng).split(16):
            p=model(policy,h[st],idx[st],legal[st])
            lp=p.log_softmax(1).masked_fill(~legal[st],0.)
            lp0b=lp0[st].masked_fill(~legal[st],0.)
            kl=(p0[st]*(lp0b-lp)).sum(1)
            wt=.10+.60*conf[st].square() if adaptive else .30
            loss=F.cross_entropy(p,y[st])+(wt*kl).mean()
            optimizer.zero_grad(); loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),1.)
            optimizer.step()

def metrics(scores,base,legal,y,records):
    p=scores.log_softmax(1); match=p.argmax(1)==y
    sequences={k:[0,0] for k in (3,5)}
    for k in sequences:
        for i in range(len(records)-k+1):
            r=records[i:i+k]
            if any(q['game']!=r[0]['game'] or q['ply']!=r[0]['ply']+2*j for j,q in enumerate(r)):
                continue
            sequences[k][1]+=1
            sequences[k][0]+=int(match[i:i+k].all())
    p0=base.log_softmax(1)
    centered=(scores.masked_fill(~legal,0)-base.masked_fill(~legal,0))
    centered=(centered-centered.sum(1,keepdim=True)/legal.sum(1,keepdim=True)).masked_fill(~legal,0)
    return dict(n=len(y),nll=float(-p[range(len(y)),y].mean()),exact=int(match.sum()),
        top3=int((p.topk(3,dim=1).indices==y[:,None]).any(1).sum()),triples=sequences[3],fives=sequences[5],
        changed=int((p.argmax(1)!=base.argmax(1)).sum()),centered_logit_mean=float(centered.abs().sum()/legal.sum()),
        frozen_kl=float((p0.exp()*(p0.masked_fill(~legal,0)-p.masked_fill(~legal,0))).sum(1).mean()))

def digest(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def run(a):
    from server import FrozenPolicy
    from research.v7_causal_benchmark import load_v6_adapter
    a.out.mkdir(exist_ok=True,parents=True)
    windows_map={p:windows(a.data/(p+'.pgn'),p) for p in BUDGET}
    gs=[set(x[0] for x in v) for v in windows_map.values()]
    if sum(map(len,gs))!=len(set.union(*gs)): raise ValueError('cross-split overlap')
    ref=FrozenPolicy(a.assets,a.threads)
    net=ref.model.model
    load_v6_adapter(ref,a.v6)
    bare=[]
    for b in net.blocks[-8:]:
        c=copy.copy(b);c._modules=b._modules.copy()
        for name in ('qkv','proj','fc1','fc2'): setattr(c,name,getattr(b,name).base)
        bare.append(c)
    net.policy.requires_grad_(False)
    policy=net.policy
    torch.manual_seed(SEED)
    units={p:cache(ref,bare,items,a.batch) for p,items in windows_map.items()}
    fit_pack=pack(units['fit'])
    variants={}
    for name in ('fixed_kl','confidence_kl'):
        torch.manual_seed(SEED)
        adapters=Native(policy.q.in_features,policy.q.out_features)
        with torch.no_grad():
            same=adapters(policy,*fit_pack[:3])
            if not torch.allclose(same[fit_pack[2]],fit_pack[3][fit_pack[2]],atol=2e-5,rtol=0.):
                raise ValueError('zero delta differs from official native policy')
        fit(adapters,policy,fit_pack,adaptive=name=='confidence_kl')
        path=a.out/(name+'.safetensors')
        from safetensors.torch import save_file
        save_file({n:t.detach().contiguous() for n,t in adapters.state_dict().items()},str(path),
                  metadata={'base':'66b21d7882bb3fb9737bc798e709671325838e5469ed6bfcf114b3abbcb48e24',
                            'rank':str(adapters.rank),'mode':name})
        variants[name]=adapters
    report={'seed':SEED,'learned':'rank 4 q/k policy-head only; fixed KL .30 vs adaptive .10+.60*pmax^2',
            'pgn_hashes':{p:digest(a.data/(p+'.pgn')) for p in BUDGET},'v6_sha256':digest(a.v6),'partitions':{}}
    with torch.no_grad():
        for name,rows in units.items():
            h,ix,legal,base,v6,y=pack(rows)
            scores={'frozen_150m':base,'published_v6':v6}
            for k,ad in variants.items(): scores[k]=ad(policy,h,ix,legal)
            report['partitions'][name]={'metrics':{k:metrics(s,base,legal,y,rows) for k,s in scores.items()},
                 'rows':[dict(game=r['game'],ply=r['ply'],target=r['target'],
                               picks={n:r['moves'][s[i].argmax().item()] for n,s in scores.items()}) for i,r in enumerate(rows)]}
    (a.out/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    print({n:x['metrics'] for n,x in report['partitions'].items()},flush=True)

def score_prior(a):
    """Match earlier v7 candidate against the native run's exact screen windows."""
    from research.v7_causal_candidate import Candidate
    from research.v7_causal_history import position_rows
    from research.unseen_benchmark import key, read_games
    chosen=windows(a.data/'screen.pgn','screen')
    need={(gid,ply) for gid,ply,_,_ in chosen}
    lookup={}
    src=a.data/'screen.jsonl'
    if src.is_file() and (a.data/'screen.done.json').is_file():
        with src.open() as f:
            for line in f:
                rec=json.loads(line)
                k=(rec['game_id'],rec['ply'])
                if k in need: lookup[k]=rec
    cached=len(lookup)==len(need)
    if not cached:
        if not a.assets: raise ValueError('incomplete shared score cache, supply --assets for frozen re-score')
        from server import FrozenPolicy
        from chessds_dsc import PositionInput
        ref=FrozenPolicy(a.assets,a.threads)
        for start in range(0,len(chosen),a.batch):
            mini=chosen[start:start+a.batch]
            for (gid,ply,b,t),p in zip(mini,ref.model.predict_batch([PositionInput(x[2]) for x in mini]),strict=True):
                moves=sorted(p.moves)
                lookup[gid,ply]={'moves':moves,'foundation_logits':[float(np.log(max(1e-40,p.moves[u]))) for u in moves],
                                  'fen':b.fen(),'actual':t}
    by_game={}
    for g in read_games(a.data/'screen.pgn'):
        gid=hashlib.sha256(' '.join(key(g)).encode()).hexdigest()
        if any(k[0]==gid for k in need):
            by_game[gid]={r['ply']:(legal,r) for _,legal,r in position_rows(g,gid)}
    c=Candidate.load(a.prior)
    zz=[];scores=[]; yy=[];records=[]
    for gid,ply,board,target in chosen:
        rec=lookup[gid,ply];legal,r=by_game[gid][ply]
        if legal!=rec['moves'] or legal[r['y']]!=target or target!=rec['actual'] or board.fen()!=rec['fen']:
            raise ValueError('prior input differs from shared screen decision')
        r['z']=torch.tensor(rec['foundation_logits'])
        zz.append(r['z']); scores.append(c(r)); yy.append(r['y']);records.append(dict(game=gid,ply=ply))
    base=torch.nn.utils.rnn.pad_sequence(zz,batch_first=True,padding_value=float('-inf'))
    score=torch.nn.utils.rnn.pad_sequence(scores,batch_first=True,padding_value=float('-inf'))
    result={'comparison':'Same screen windows as native report, exact alignment by game hash, ply, FEN and UCI',
            'model_sha256':digest(a.prior),'shared_cache_sha256':digest(src) if cached else None,
            'metrics':metrics(score,base,torch.isfinite(base),torch.tensor(yy),records)}
    report=json.loads((a.out/'report.json').read_text())
    screens=report['partitions']['screen']['rows']
    for i,(r,z,v) in enumerate(zip(screens,zz,scores,strict=True)):
        gid,ply,_,target=chosen[i]
        rec=lookup[gid,ply]
        if (r['game'],r['ply'],r['target'])!=(gid,ply,target): raise ValueError('native screen records mismatch')
        if rec['moves'][z.argmax()]!=r['picks']['frozen_150m']: raise ValueError('exact frozen policy picks differ')
        r['picks']['published_prior_v7']=rec['moves'][v.argmax()]
    report['prior_v7_same_screen']=result
    (a.out/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    print(result,flush=True)

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    for n in ('data','out'): a.add_argument('--'+n,type=Path,required=True)
    for n in ('assets','v6','prior'): a.add_argument('--'+n,type=Path)
    a.add_argument('--threads',type=int,default=2);a.add_argument('--batch',type=int,default=12)
    ns=a.parse_args()
    if ns.prior:
        torch.set_num_threads(ns.threads)
        score_prior(ns)
    else:
        if not ns.assets or not ns.v6: a.error('native fit requires --assets and --v6')
        run(ns)
