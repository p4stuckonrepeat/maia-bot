"""Offline representation probe: frozen native DSC activations, not a move-policy change."""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import time
import numpy as np
import torch

from chessds_dsc.predictor import PositionInput
from research.unseen_benchmark import read_games, key, fingerprint
from assets import EXPECTED

PROJ_SEED=630476
ARCHIVE_SHA="4fef900575a39450bfe953fd60ede363c2d72994fdf388494374d68708588afd"

def digest(path):
    with path.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()

def allowed(path):
    if any("reserve" in str(s).casefold() for s in path.resolve().parts):
        raise ValueError(f"probe has no reserve access: {path.name}")
    return path

def game_id(g):
    return hashlib.sha256(" ".join(key(g)).encode()).hexdigest()

def boards(paths, requests):
    wanted=defaultdict(set)
    for r in requests:
        wanted[r["game_id"]].add(int(r["ply"]))
    lookup={}
    seen=set()
    pgn_fingerprints={}
    for path in paths:
        games=list(read_games(allowed(path)))
        pgn_fingerprints[str(path)]={"sha256":digest(path),"games":len(games),
                                    "fingerprint":fingerprint([key(g) for g in games])}
        for g in games:
            ident=game_id(g)
            if ident in seen: raise ValueError("duplicate completed game across supplied partitions")
            seen.add(ident)
            if ident not in wanted: continue
            b=g.board()
            for ply,m in enumerate(g.mainline_moves()):
                if ply in wanted[ident]:
                    lookup[ident,ply]=b.copy(stack=True)
                b.push(m)
    if set(lookup)!={(g,p) for g,ps in wanted.items() for p in ps}:
        raise ValueError("some requested game/ply references do not exist in completed PGNs")
    ordered=[]
    for r in requests:
        ply=int(r["ply"])
        b=lookup[r["game_id"],ply]
        if len(b.move_stack)!=ply:
            raise ValueError("replay did not preserve strictly past move stack")
        if "fen" in r and r["fen"] not in (b.fen()," ".join(b.fen().split()[:4])):
            raise ValueError("matched probe FEN mismatch")
        if "mover_white" in r and bool(r["mover_white"])!=b.turn:
            raise ValueError("matched probe color mismatch")
        ordered.append(b)
    return ordered,pgn_fingerprints

def projection(width, dim):
    rng=np.random.default_rng(PROJ_SEED)
    a=rng.standard_normal(size=(width,dim),dtype=np.float32)
    return torch.from_numpy(a / np.sqrt(np.float32(width)))

def pool(h, project):
    if h.dtype!=torch.float32 or h.ndim!=3 or h.shape[1]!=64 or h.shape[2]!=project.shape[0]:
        raise ValueError("expected native FP32 final normalized square states")
    # Keep multiple coarse spatial regions and global mean/max. The projection is fixed
    # before labels and invariant across splits/positions. Width is 6*output dimension.
    cells=h.reshape(len(h),8,8,h.shape[-1])
    blocks=[h.mean(1),h.amax(1)]
    blocks.extend(cells[:,i:i+4,j:j+4].mean(dim=(1,2)) for i,j in [(0,0),(0,4),(4,0),(4,4)])
    return torch.cat([x@project for x in blocks],1)

def encode(b, request, position_only):
    # Strength/context are fixed at released defaults to preclude exposure of player labels.
    return PositionInput(b,use_history=False if position_only else None)

def hidden_features(ref, positions, requests, batch=24, dim=24, position_only=False):
    net=ref.model.model
    proj=projection(net.cfg.width,dim)
    hooks=[]
    result=[]
    token=net.ln_f.register_forward_hook(lambda m,x,y: hooks.append(y.detach()))
    try:
        start=time.monotonic()
        for i in range(0,len(positions),batch):
            bb=positions[i:i+batch]; rr=requests[i:i+batch]
            inp=[encode(b,r,position_only) for b,r in zip(bb,rr,strict=True)]
            with torch.inference_mode():
                out=ref.model.predict_batch(inp)
                if len(hooks)!=1 or len(hooks[0])!=len(bb):
                    raise RuntimeError("detected unexpected native pass")
                for b,p in zip(bb,out,strict=True):
                    if set(p.moves)!={m.uci() for m in b.legal_moves}:
                        raise ValueError("native legality mismatch")
                    if position_only and p.inputs.history_boards:
                        raise ValueError("position-only mask failed")
                result.append(pool(hooks.pop(),proj).cpu().numpy())
            if i==0 or (i//batch)%4==3:
                print(f"{min(i+batch,len(positions))}/{len(positions)} in {time.monotonic()-start:.1f}s"
                      f" ({'masked native history' if position_only else 'full native history'})",flush=True)
    finally:
        token.remove()
    return np.concatenate(result,axis=0)

def extract(a):
    rows=[json.loads(line) for line in allowed(a.rows).read_text().splitlines() if line.strip()]
    if not rows or len({(r["game_id"],int(r["ply"])) for r in rows})!=len(rows):
        raise ValueError("empty or duplicated requested rows")
    pos, pg=boards(a.pgn,rows)
    from server import FrozenPolicy
    ref=FrozenPolicy(a.assets,a.threads)
    history=hidden_features(ref,pos,rows,a.batch,a.dim)
    board_only=None
    if a.position_only:
        board_only=hidden_features(ref,pos,rows,a.batch,a.dim,True)
    arr={"game_id":np.asarray([r["game_id"] for r in rows]),"ply":np.asarray([r["ply"] for r in rows]),
         "x_dsc":history}
    if board_only is not None: arr["x_dsc_position"]=board_only
    a.output.parent.mkdir(exist_ok=True,parents=True)
    np.savez_compressed(a.output,**arr)
    manifest={"rows":len(rows),"game_count":len(set(arr["game_id"])),"dim":history.shape[1],
              "proj_seed":PROJ_SEED,"pgn":pg,"request_sha256":digest(a.rows),
              "weights_and_config":EXPECTED,"file_sha256":digest(a.output),
              "contains_no_history_ablation":board_only is not None,
              "notes":"Official float32 frozen DSC; final encoder LayerNorm, global mean, global max, 4 quadrants. Frozen position condition and no Elo/identity injection. No policy adaptation."}
    a.output.with_suffix(".json").write_text(json.dumps(manifest,indent=2)+"\n")
    print(json.dumps(manifest,indent=2),flush=True)

def load_npz(path):
    with np.load(allowed(path),allow_pickle=False) as z:
        return {k:z[k] for k in z.files}

def choose_rows(d,limit,pergame):
    bygame=defaultdict(list); byplayer=defaultdict(list)
    for i,g in enumerate(d['game']): bygame[str(g)].append(i)
    for g,ids in bygame.items(): byplayer[str(d['player'][ids[0]])].append(g)
    for player in byplayer:
        byplayer[player].sort(key=lambda s:hashlib.sha256((str(PROJ_SEED)+s).encode()).hexdigest())
    order=[byplayer[p][j] for j in range(max(map(len,byplayer.values()))) for p in sorted(byplayer) if j<len(byplayer[p])]
    selected=[]
    for g in order:
        ids=sorted(bygame[g],key=lambda i:int(d['ply'][i]))
        selected.extend(ids[j] for j in np.linspace(0,len(ids)-1,min(len(ids),pergame),dtype=int))
        if len(selected)>=limit: break
    return np.asarray(sorted(selected[:limit]))

def matrix(d): return np.asarray(d,dtype=np.float64).reshape(len(d),-1)

def design(d,z):
    h=d['history']
    end=h[:,-1]
    ctl=np.column_stack((matrix(d['confound']),matrix(end)))
    past=h[:,:-1]-h[:,-1:]
    if 'history_mask' in d:
        m=d['history_mask'][:,:-1]
        past=past*m.reshape(m.shape+(1,)*(past.ndim-m.ndim))
        history=np.column_stack((matrix(past),matrix(m)))
    else: history=matrix(past)
    dsc=matrix(z['x_dsc'])
    out={'position_controls':ctl,'position+dense':np.column_stack((ctl,history)),
         'position+dsc':np.column_stack((ctl,dsc)),
         'position+dsc+dense':np.column_stack((ctl,dsc,history))}
    if 'x_dsc_position' in z:
        out['position+dsc_no_history']=np.column_stack((ctl,matrix(z['x_dsc_position'])))
    if 'learned' in d:
        learned=matrix(d['learned'])
        out['position+learned']=np.column_stack((ctl,learned))
        out['position+dsc+learned']=np.column_stack((ctl,dsc,learned))
        out['position+dsc+dense+learned']=np.column_stack((ctl,dsc,history,learned))
    return out

def target(d):
    y=matrix(d['target'])
    m=d.get('target_mask', d.get('mask'))
    mask=np.isfinite(y)
    if m is not None and m.shape==d['target'].shape: mask &= matrix(m).astype(bool)
    return y,mask

def ridge(matrices,targets):
    train,dev,screen=matrices
    yy,mm=targets[0];dy,dm=targets[1];sy,sm=targets[2]
    xp=train.mean(0); ss=train.std(0); use=ss>1e-7
    train,dev,screen=(np.clip((x[:,use]-xp[use])/ss[use],-12.,12.) for x in (train,dev,screen))
    predictions=np.full_like(sy,np.nan)
    std=np.full(sy.shape[1],np.nan)
    regs={}
    groups=defaultdict(list)
    for j in range(yy.shape[1]):
        if int(mm[:,j].sum())>=8 and int(dm[:,j].sum())>=5:
            groups[mm[:,j].tobytes()].append(j)
    for cols in groups.values():
        idx=mm[:,cols[0]]; tx=train[idx]; y=yy[np.ix_(idx,cols)]
        bar=y.mean(0); mu=tx.mean(0); scale=y.std(0)
        std[cols]=np.where(scale>1e-8,scale,1.)
        u,s,vt=np.linalg.svd(tx-mu,full_matrices=False)
        weighted=u.T@(y-bar)
        best=[float('inf')]*len(cols)
        for reg in (.01,.1,1.,10.):
            coef=vt.T@((s/(s*s+reg*len(y)))[:,None]*weighted)
            dyp=(dev-mu)@coef+bar
            syp=(screen-mu)@coef+bar
            for k,j in enumerate(cols):
                ok=dm[:,j]
                err=np.mean((dy[ok,j]-dyp[ok,k])**2)/(std[j]**2)
                if err<best[k]:
                    best[k]=err; predictions[:,j]=syp[:,k]; regs[j]=reg
    error=np.where(sm,(predictions-sy)**2/(std**2),np.nan)
    return error, regs, int(use.sum())

def evaluate(inputs,names):
    d,z=zip(*inputs)
    ids=[set(c['game']) for c in d]
    if ids[0]&ids[1] or ids[0]&ids[2] or ids[1]&ids[2]:
        raise ValueError('game overlap')
    blocks=[design(r,m) for r,m in zip(d,z,strict=True)]
    y=[target(r) for r in d]
    names=list(names or [str(i) for i in range(y[0][0].shape[1])])
    if len(names)!=y[0][0].shape[1]: raise ValueError('target names shape')
    groups=d[2]['game']; games=np.unique(groups)
    draws=np.random.default_rng(PROJ_SEED).integers(len(games),size=(3000,len(games)))
    event_values=d[2]['event']
    events=np.unique(event_values)
    event_draws=np.random.default_rng(PROJ_SEED).integers(len(events),size=(3000,len(events)))
    errors={}
    report={}
    for k in blocks[0]:
        err,regs,dim=ridge([v[k] for v in blocks],y)
        errors[k]=err
        report[k]={'dimension':dim,'targets':{
          names[j]:{'count':int(np.isfinite(err[:,j]).sum()),'normalized_mse':float(np.nanmean(err[:,j])),
                    'dev_selected_l2':r} for j,r in regs.items() if np.isfinite(err[:,j]).any()}}
    for test,ref in [('position+dense','position_controls'),('position+dsc','position_controls'),
                     ('position+dsc+dense','position+dsc'),('position+dsc+dense','position+dense'),
                     ('position+dsc_no_history','position+dsc'),('position+dsc+learned','position+dsc'),
                     ('position+dsc+dense+learned','position+dsc+dense'),
                     ('position+learned','position_controls'),('position+dsc+learned','position+learned')]:
        if not (test in errors and ref in errors): continue
        diff=errors[test]-errors[ref]
        result={}
        for j,name in enumerate(names+['pooled_all_targets']):
            delta=diff[:,j:j+1] if j<len(names) else diff
            ok=np.isfinite(delta)
            if not ok.any(): continue
            grouped=np.asarray([(np.nansum(delta[groups==g]),int(ok[groups==g].sum())) for g in games])
            counts=grouped[draws].sum(1)
            use=counts[:,1]>0
            ci=np.quantile(counts[use,0]/counts[use,1],[.025,.975])
            result[name]={'n':int(ok.sum()),'delta_normalized_mse':float(np.nanmean(delta)),
                          'game_paired_ci95':ci.tolist()}
            event_chunks=np.asarray([(np.nansum(delta[event_values==g]),int(ok[event_values==g].sum())) for g in events])
            e=event_chunks[event_draws].sum(1)
            use=e[:,1]>0
            result[name]['event_paired_ci95']=np.quantile(e[use,0]/e[use,1],[.025,.975]).tolist()
            result[name]['n_event_groups']=int(np.sum(event_chunks[:,1]>0))
        for player in np.unique(d[2]['player']):
            select=d[2]['player']==player
            gg=groups[select]; zz=diff[select]; ok=np.isfinite(zz)
            if not ok.any(): continue
            players_games=np.unique(gg)
            chunk=np.asarray([(np.nansum(zz[gg==g]),int(ok[gg==g].sum())) for g in players_games])
            ii=np.random.default_rng(PROJ_SEED).integers(len(players_games),size=(3000,len(players_games)))
            stats=chunk[ii].sum(1)
            use=stats[:,1]>0
            ci=np.quantile(stats[use,0]/stats[use,1],[.025,.975])
            result.setdefault('by_player_pooled',{})[str(player)]={
                'games':len(players_games),'n':int(ok.sum()),'delta_normalized_mse':float(np.nanmean(zz)),
                'game_paired_ci95':ci.tolist()}
        report[test].setdefault('comparison',{})[ref]=result
    return report

def experiment(a):
    if a.archive and digest(a.archive)!=ARCHIVE_SHA: raise ValueError('Tal archive hash mismatch')
    a.output.mkdir(parents=True,exist_ok=True)
    inputs=[]; report_inputs={}; ref=None; target_names=None
    for name in ('train','dev','screen'):
        path=a.features/(name+'.npz'); d=load_npz(path)
        ix=choose_rows(d,getattr(a,name),a.points_per_game)
        req=[]
        for i in ix:
            r={'game_id':str(d['game'][i]),'ply':int(d['ply'][i])}
            if 'side' in d and d['side'].dtype.kind in ('b','i','u'): r['mover_white']=bool(d['side'][i])
            if 'fen' in d: r['fen']=str(d['fen'][i])
            req.append(r)
        if len(set((r['game_id'],r['ply']) for r in req))!=len(req): raise ValueError('duplicated actor turn')
        pgn=allowed(a.pgn_dir/(name+'.pgn'))
        out=a.output/(name+'.npz')
        projection_keys=[r['game_id'] for r in req]; ply=[r['ply'] for r in req]
        if a.reuse and out.exists():
            arr=load_npz(out)
            if arr['game_id'].tolist()!=projection_keys or arr['ply'].tolist()!=ply: raise ValueError('cached join mismatch')
        else:
            bb,_=boards([pgn],req)
            if ref is None:
                from server import FrozenPolicy
                ref=FrozenPolicy(a.assets,a.threads)
            print(name,len(req),len(set(projection_keys)),flush=True)
            arr={'game_id':np.asarray(projection_keys),'ply':np.asarray(ply),'row_index':ix,
                 'x_dsc':hidden_features(ref,bb,req,a.batch,a.dim)}
            if a.position_only: arr['x_dsc_position']=hidden_features(ref,bb,req,a.batch,a.dim,True)
            np.savez_compressed(out,**arr)
        picked={k:v[ix] for k,v in d.items() if v.ndim and len(v)==len(d['game'])}
        if a.learned_dir:
            embed_path=a.learned_dir/(a.learned_arm+'.'+name+'.representation.npz')
            learned=load_npz(embed_path)
            if str(learned['source_sha256'])!=digest(path) or not np.array_equal(learned['game'],d['game']) or not np.array_equal(learned['ply'],d['ply']):
                raise ValueError('learned embeddings do not align with frozen observed actor turns')
            picked['learned']=learned['embedding'][ix]
        inputs.append((picked,arr))
        report_inputs[name]={'source_sha256':digest(path),'pgn_sha256':digest(pgn),'dsc_sha256':digest(out),
                             'rows':len(ix),'games':len(set(projection_keys)),
                             'learned_sha256':digest(embed_path) if a.learned_dir else None,
                             'players':{str(k):int(np.sum(d['player'][ix]==k)) for k in np.unique(d['player'][ix])}}
        if name=='train':
            target_names=d.get('target_names')
            if target_names is not None:
                target_names=target_names.flatten().tolist()
                y=d['target']
                if y.ndim==3 and y.shape[1]==3 and y.shape[2]==len(target_names):
                    target_names=[f't+{h}:{k}' for h in (1,2,4) for k in target_names]
    if target_names is None:
        from research.v7_repr_features import TARGET_NAMES, HORIZONS
        target_names=[f't+{h}:{k}' for h in HORIZONS for k in TARGET_NAMES]
    names=a.names.split(',') if a.names else target_names
    results=evaluate(inputs,names)
    report={'weights':EXPECTED,'projection_seed':PROJ_SEED,'inputs':report_inputs,'results':results,
            'metric':'MSE normalized by fit target variance, lower better. Ridge dev selected independently per representation and target. Paired 3000 game bootstrap.',
            'position_controls':'Position confounds plus full current tracked-piece snapshot (includes same pre-move piece-age metadata, no earlier snapshots). Ratings and availability are explicit covariates.',
            'scope':'Exploratory scientific probe only. No output-policy training, modification, or reserve access.'}
    (a.output/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    print(json.dumps(report_inputs,indent=2),flush=True)

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    cmd=p.add_subparsers(dest='command',required=True)
    ex=cmd.add_parser('extract')
    for n in ('assets','rows','output'):
        ex.add_argument('--'+n,type=Path,required=True)
    ex.add_argument('--pgn',type=Path,nargs='+',required=True)
    ex.add_argument('--threads',type=int,default=4)
    ex.add_argument('--batch',type=int,default=24)
    ex.add_argument('--dim',type=int,default=24)
    ex.add_argument('--position-only',action='store_true')
    ex.set_defaults(fn=extract)
    ep=cmd.add_parser('experiment')
    for n in ('assets','features','pgn-dir','output'):
        ep.add_argument('--'+n,type=Path,required=True)
    ep.add_argument('--archive',type=Path)
    ep.add_argument('--threads',type=int,default=3)
    ep.add_argument('--batch',type=int,default=24)
    ep.add_argument('--dim',type=int,default=16)
    ep.add_argument('--points-per-game',type=int,default=6)
    ep.add_argument('--train',type=int,default=500)
    ep.add_argument('--dev',type=int,default=220)
    ep.add_argument('--screen',type=int,default=250)
    ep.add_argument('--position-only',action='store_true')
    ep.add_argument('--reuse',action='store_true')
    ep.add_argument('--learned-dir',type=Path)
    ep.add_argument('--learned-arm',default='ordered')
    ep.add_argument('--names',default='')
    ep.set_defaults(fn=experiment)
    a=p.parse_args(argv); a.fn(a)

if __name__=='__main__': main()
