"""Fresh matched standalone Tal freeze references; no reserve or live scoring."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import time

import chess
import numpy as np
import torch

from research.unseen_benchmark import read_games, key, fingerprint, side_for, phase
from research.v7_causal_history import causal_row, snapshot
from research.v7_causal_candidate import Candidate
from research.v7_counterfactual_data import collect, digest, SOURCE_SHA
from research.v7_causal_benchmark import load_v6_adapter

PAIRS_SHA='a7799e89d2682ba1def4d494d7c2051fc771896422595e908026f2ed48b85cd6'
V6_SHA='9115e11b58b89772cfade96b4a86444ee541c64c81fe804a0b248db5217b8774'
D79_SHA='883d7ec3b90c210ad9e2aa1b415db117955c8dded3e63ec45e464e8f89dfd233'
C79_SHA='79a34c15dbc3cea6b3ca3dcca4a84a041d0cf2d6a80593900a76dde6fb883f6f'

def allowed(p):
    if any('reserve' in str(z).casefold() for z in p.resolve().parts):
        raise ValueError('reserve not allowed')
    return p

def split(a):
    src=allowed(a.corpus/(a.partition+'.pgn'))
    manifest=json.loads(allowed(a.corpus/'manifest.json').read_text())
    screen=manifest['parts'][a.partition]
    if digest(allowed(a.archive))!=SOURCE_SHA or manifest['archive_sha256']!=SOURCE_SHA or digest(src)!=screen['pgn_sha256']:
        raise ValueError('archive/screen source pin mismatch')
    gg=list(read_games(src)); ks=[key(g) for g in gg]
    if len(gg)!=screen['games'] or len(ks)!=len(set(ks)) or fingerprint(ks)!=screen['fingerprint']:
        raise ValueError('corpus hash/fingerprint mismatch')
    if a.games>len(gg) or not 1<=a.games<=48: raise ValueError('unexpected requested screen size')
    gg=gg[:a.games]
    material=[]
    for i,g in enumerate(gg):
        gid=hashlib.sha256(' '.join(key(g)).encode()).hexdigest()
        b=g.board(); side=side_for(g,"Tal"); states=[]
        compute_features=a.stage in ("alternatives","all")
        for ply,move in enumerate(g.mainline_moves()):
            if compute_features: states.append(snapshot(b,side))
            if b.turn==side:
                legal,r=(causal_row(b,side,states) if compute_features else
                         (sorted(x.uci() for x in b.legal_moves),
                          {"phase":phase(b),"fen_key":" ".join(b.fen().split()[:4])}))
                meta={'game_id':gid,'game_index':i,'ply':ply,'fen':b.fen(),'fen_key':r['fen_key'],
                      'actual':move.uci(),'phase':r['phase'],'event':g.headers.get('Event',''),
                      'site':g.headers.get('Site',''),'year':g.headers.get('Date','')[:4]}
                if len(b.move_stack)!=ply or meta['actual'] not in legal: raise ValueError('causal board history mismatch')
                material.append((meta,b.copy(stack=True),legal,r))
            b.push(move)
    return material,{'games':len(gg),'positions':len(material),'archive_sha256':SOURCE_SHA,
                    'partition':a.partition,'partition_pgn_sha256':screen['pgn_sha256'],'prefix_fingerprint':fingerprint([key(g) for g in gg])}

def atomic_json(path,obj):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj,indent=2,allow_nan=False)+'\n')
    tmp.replace(path)

def stage_native(a, material, manifest):
    from server import FrozenPolicy
    ref=FrozenPolicy(a.assets,a.threads)
    load_v6_adapter(ref,a.v6)
    output=a.output/(a.partition+'-native.jsonl')
    summary=collect(a,ref,[(r,b) for r,b,_,_ in material],output)
    atomic_json(a.output/(a.partition+'-native.done.json'),summary|manifest)

def load79(root):
    from chessds_dsc import DSC
    p=root/'dsc-79m-v1.safetensors'; c=root/'dsc-79m-v1.json'
    if digest(p)!=D79_SHA or digest(c)!=C79_SHA:
        raise ValueError('official DSC79M weights/config mismatch')
    m=DSC.load(checkpoint_path=p,device='cpu')
    if not m.uses_history or m.model_id!='dsc-79m-v1': raise ValueError('incorrect DSC79M model')
    return m

def log_aligned(pred,legal):
    if set(pred)!=set(legal): raise ValueError('alternative legal support mismatch')
    q=np.asarray([pred[m] for m in legal],dtype=np.float64)
    if not (q>=0).all() or abs(q.sum()-1)>2e-6 or not np.isfinite(q).all():
        raise ValueError('alternative probability normalization error')
    q=np.maximum(q,1e-37)
    return (np.log(q)-np.log(q.sum())).tolist()

def stage_alternatives(a,material,manifest):
    from chessds_dsc.predictor import PositionInput
    if digest(a.pairs)!=PAIRS_SHA: raise ValueError('prior v7 pairs checkpoint hash mismatch')
    native=a.output/(a.partition+'-native.jsonl')
    legal_manifest=json.loads((a.output/(a.partition+'-native.done.json')).read_text())
    if legal_manifest['sha256']!=digest(native) or any(legal_manifest[x]!=v for x,v in manifest.items()):
        raise ValueError('native score cache/source mismatch')
    rows=[json.loads(line) for line in native.read_text().splitlines()]
    if len(rows)!=len(material): raise ValueError('native cohort error')
    torch.set_num_threads(a.threads)
    if a.stage!='all': torch.set_num_interop_threads(1)
    model=load79(a.assets)
    pairs=Candidate.load(a.pairs)
    output=a.output/(a.partition+'.jsonl')
    start=time.monotonic()
    with output.open('w',buffering=1) as f, torch.inference_mode():
        for i in range(0,len(rows),a.batch):
            part=material[i:i+a.batch]
            dsc=model.predict_batch([PositionInput(x[1]) for x in part])
            for new,(meta,b,legal,features),d in zip(rows[i:i+a.batch],part,dsc,strict=True):
                if new['moves']!=legal or any(new[k]!=v for k,v in meta.items()):
                    raise ValueError('reference row join mismatch')
                z=torch.tensor(new['foundation_logits']).clamp_min(np.log(1e-12))
                v7=pairs(features|{'z':z}).log_softmax(-1).tolist()
                obj=new|{'dsc79_logits':log_aligned(d.moves,legal),'v7_pairs_logits':v7}
                f.write(json.dumps(obj,separators=(',',':'),allow_nan=False)+'\n')
            if not i or (i//a.batch)%4==3:
                print('alternatives',min(i+a.batch,len(rows)),'/',len(rows),round(time.monotonic()-start,1),flush=True)
    from assets import EXPECTED
    summary=manifest|{'sha256':digest(output),'seconds':time.monotonic()-start,'assets':EXPECTED,
                      'v6_sha256':V6_SHA,'v7_pairs_sha256':PAIRS_SHA,'dsc79_sha256':D79_SHA,
                      'dsc79_config_sha256':C79_SHA,
                      'format':'aligned legal UCI log probabilities. Exact v6 FP32 reference uses shared recalculation of identical CPU prefix; v7 pairs uses prior frozen candidate with 1e-12 flooring and historical strength selected 0.0, so no v7 archive prior.'}
    atomic_json(a.output/(a.partition+'.done.json'),summary)
    report=audit(output,summary)
    atomic_json(a.output/('results.json' if a.partition=='screen' else 'results-dev.json'),report)

def audit(path,manifest):
    if digest(path)!=manifest['sha256']: raise ValueError('completed score digest')
    by=defaultdict(list)
    policies=None
    for line in path.read_text().splitlines():
        r=json.loads(line)
        if policies is None: policies=sorted(k for k in r if k.endswith('_logits'))
        legal=r['moves']
        if sorted(set(legal))!=legal or r['actual'] not in legal: raise ValueError('bad shared legal support')
        z=np.array([r[k] for k in policies])
        if z.shape!=(len(policies),len(legal)) or not np.isfinite(z).all() or not np.allclose(np.exp(z).sum(1),1.,atol=2e-6):
            raise ValueError('invalid per-policy legal normalization')
        y=legal.index(r['actual'])
        by[r['game_id']].append((r,z.argmax(1)==y,-z[:,y]))
    if len(by)!=manifest['games'] or sum(map(len,by.values()))!=manifest['positions']: raise ValueError('incomplete screen')
    results={}
    buckets=('all','post_opening','late3','late5')
    stats={k:[] for k in buckets}
    for rows in by.values():
        ps=[r[0]['ply'] for r in rows]
        if len(set(ps))!=len(ps) or any(b!=a+2 for a,b in zip(ps,ps[1:])):
            raise ValueError('expected full consecutive Tal turns')
        g={k:np.zeros((len(policies),3)) for k in buckets}
        for i,(r,h,nll) in enumerate(rows):
            item=np.column_stack((np.ones(len(policies)),h,nll))
            g['all']+=item
            if r['phase']!='opening': g['post_opening']+=item
            for k in (3,5):
                win=rows[i:i+k]
                if len(win)==k and all(z[0]['phase']!='opening' for z in win):
                    g[f'late{k}']+=np.column_stack((np.ones(len(policies)),np.stack([z[1] for z in win]).all(0),np.zeros(len(policies))))
        for k in buckets: stats[k].append(g[k])
    pick=np.random.default_rng(83).integers(len(by),size=(3000,len(by)))
    event=[tuple(' '.join(rows[0][0][x].casefold().split()) for x in ('event','site','year')) for rows in by.values()]
    ev=sorted(set(event))
    pick_event=np.random.default_rng(83).integers(len(ev),size=(3000,len(ev)))
    b=policies.index('foundation_logits')
    for k,data in stats.items():
        arr=np.stack(data); totals=arr.sum(0); boot=arr[pick].sum(1)
        event_groups=np.stack([arr[np.asarray([x==e for x in event])].sum(0) for e in ev])
        eb=event_groups[pick_event].sum(1)
        n=totals[0,0]
        if not n: continue
        vals={}
        for i,p in enumerate(policies):
            keep=boot[:,i,0]>0
            d=(boot[keep,i,1]-boot[keep,b,1])/boot[keep,i,0]
            ek=eb[:,i,0]>0
            ed=(eb[ek,i,1]-eb[ek,b,1])/eb[ek,i,0]
            vals[p]={'correct':int(totals[i,1]),'exact':totals[i,1]/n,
                     'delta_exact_vs_150m_ci95':np.quantile(d,[.025,.975]).tolist(),
                     'event_delta_exact_vs_150m_ci95':np.quantile(ed,[.025,.975]).tolist()}
            if not k.startswith('late'):
                d=(boot[keep,i,2]-boot[keep,b,2])/boot[keep,i,0]
                ed=(eb[ek,i,2]-eb[ek,b,2])/eb[ek,i,0]
                vals[p].update(nll=totals[i,2]/n,delta_nll_vs_150m_ci95=np.quantile(d,[.025,.975]).tolist(),
                               event_delta_nll_vs_150m_ci95=np.quantile(ed,[.025,.975]).tolist())
        results[k]={'n':int(n),'scores':vals}
    return {'split':manifest,'buckets':results,'event_site_year_groups':len(ev),'note':'Game-paired primary and event/site/year sensitivity 3000-draw intervals. Post-opening defined by the historical candidate phase function. Reserve not accessed.'}

def stage_maia(a, material, manifest):
    from types import SimpleNamespace
    from maia3.dataset import tokenize_board, get_historical_tokens, get_legal_moves_mask
    from maia3.model_registry import resolve_model_spec
    from maia3.models import MAIA3Model
    from maia3.utils import get_all_possible_moves, mirror_move
    from importlib.metadata import distribution
    checkpoint=a.maia
    sha='bce6cd1af5f0399ac7eed33fabb7a6a2ef6193662c2740f262bf93af7bfb3569'
    code='1e13597c42d4858b7cfd7cfdae01e297263364b2'
    dist=json.loads(distribution('maia3').read_text('direct_url.json'))
    if dist['vcs_info']['commit_id']!=code or checkpoint.stat().st_size!=91799307 or digest(checkpoint)!=sha:
        raise ValueError('Maia3 official checkpoint/code pin mismatch')
    cfg=SimpleNamespace(**resolve_model_spec('maia3-23m').config)
    net=MAIA3Model(cfg)
    weight=torch.load(checkpoint,map_location='cpu',weights_only=True)
    state=weight.pop('model_state_dict') if 'model_state_dict' in weight else weight
    net.load_state_dict({k.replace('smolgen','gab'):v for k,v in state.items()},strict=True)
    net.eval()
    del state,weight
    indices={k:i for i,k in enumerate(get_all_possible_moves())}
    def tokens(b):
        cursor=b.copy(stack=True); hist=[tokenize_board(cursor)]
        while len(hist)<cfg.history and cursor.move_stack:
            cursor.pop();hist.append(tokenize_board(cursor))
        return get_historical_tokens(hist[::-1],cfg,0.,0.,0.,0.)
    native=a.output/'screen.jsonl'
    marker=json.loads((a.output/(a.partition+'.done.json')).read_text())
    if marker['sha256']!=digest(native) or any(marker[x]!=v for x,v in manifest.items()):
        raise ValueError('original combined-cache mismatch')
    rows=[json.loads(line) for line in native.read_text().splitlines()]
    output=a.output/'screen-with-maia.jsonl'
    start=time.monotonic()
    with output.open('w',buffering=1) as f, torch.inference_mode():
        for i in range(0,len(rows),a.batch):
            part=material[i:i+a.batch]
            tok=torch.stack([tokens(x[1]) for x in part])
            el=torch.full((len(tok),),2578,dtype=torch.long)
            z,_,_=net(tok,el,el)
            for row,(meta,board,legal,features),p in zip(rows[i:i+a.batch],part,z,strict=True):
                if row['moves']!=legal or any(row[k]!=v for k,v in meta.items()):
                    raise ValueError('official Maia row join mismatch')
                ids=[indices[u if board.turn else mirror_move(u)] for u in legal]
                check=set(torch.where(get_legal_moves_mask(board,indices))[0].tolist())
                if set(ids)!=check or len(ids)!=len(set(ids)):
                    raise ValueError('official Maia legal support differs')
                q=p[ids].float().log_softmax(-1).tolist()
                f.write(json.dumps(row|{'maia3_23_logits':q},separators=(',',':'),allow_nan=False)+'\n')
            if not i or (i//a.batch)%4==3:
                print('maia3',min(i+a.batch,len(rows)),'/',len(rows),round(time.monotonic()-start,1),flush=True)
    combined=marker|{'sha256':digest(output),'maia3_source':'https://huggingface.co/UofTCSSLab/Maia3-23M/tree/51a0145a8178046f7de23119160b136672deeb2b',
                    'maia3_sha256':sha,'maia3_code_commit':code,'maia3_elo_each':2578,
                    'maia3_notes':'Official 23M cross-family control, no search; identical historical boards and legal support. Numeric Elo matched; Maia3 learned Lichess Elo, not the same rating-system semantics as DSC FIDE.'}
    atomic_json(a.output/'screen-with-maia.done.json',combined)
    atomic_json(a.output/'results-with-maia.json',audit(output,combined))

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('assets','archive','corpus','v6','pairs','output'): p.add_argument('--'+n,type=Path,required=True)
    p.add_argument('--maia',type=Path)
    p.add_argument('--threads',type=int,default=3)
    p.add_argument('--batch',type=int,default=24)
    p.add_argument('--games',type=int,default=48)
    p.add_argument('--partition',choices=('dev','screen'),default='screen')
    p.add_argument('--stage',choices=('all','native','alternatives','maia'),default='all')
    a=p.parse_args(argv)
    if not 1<=a.threads<=3 or not 1<=a.batch<=64: raise ValueError('CPU resource budget')
    a.output.mkdir(parents=True,exist_ok=True)
    torch.set_num_threads(a.threads)
    items, manifest=split(a)
    print(manifest,flush=True)
    if a.stage in ('all','native'): stage_native(a,items,manifest)
    if a.stage in ('all','alternatives'):
        stage_alternatives(a,items,manifest)
    if a.stage=='maia':
        if a.maia is None: p.error('--maia is required in maia stage')
        torch.set_num_interop_threads(1)
        stage_maia(a,items,manifest)

if __name__=='__main__': main()
