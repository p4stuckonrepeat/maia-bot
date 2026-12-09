"""Reference-blind, bounded Stockfish adjudication for prespecified offline fixtures."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import tempfile

import chess
import chess.engine

STOCKFISH_SHA='7fecbc0b26454b62be5e3b237b58dc5666401b56e520aeb1b0bf8f53fa8f2ef3'
SPLITS={'train','fit','dev','validation','screen','test','external','development','qualification'}
VALUES={1:100,2:300,3:320,4:500,5:900}
HORIZONS=(2,4,6)
RISK_CP=200
REFUTED_CP=150
VIABLE_CP=60
MATE_CP=4500

def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def payload(obj):
    return json.dumps(obj,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def fp(obj):return hashlib.sha256(payload(obj)).hexdigest()

def validate(record):
    keys=('id','game_id','split','ply','history','fen','side','actual','alternatives')
    r={k:record[k] for k in keys}
    if r['split'] not in SPLITS or type(r['ply']) is not int or r['ply']<0:
        raise ValueError('unknown, sealed or malformed split/ply')
    if not isinstance(r['id'],str) or not r['id'] or not isinstance(r['game_id'],str) or not r['game_id']:
        raise ValueError('fixture IDs must be nonempty strings')
    if len(r['history'])!=r['ply'] or len(r['history'])>512:
        raise ValueError('history length mismatch')
    b=chess.Board()
    for u in r['history']: b.push_uci(u)
    if b.fen()!=r['fen'] or r['side']!=('white' if b.turn else 'black') or b.is_game_over():
        raise ValueError('board does not match causal prefix')
    proposed=[{'move':x['move'],'kind':x['kind']} for x in r['alternatives']]
    moves=[a['move'] for a in proposed]
    if not 2<=len(moves)<=4 or len(set(moves))!=len(moves) or moves[0]!=r['actual'] or proposed[0]['kind']!='historical':
        raise ValueError('require actual first and one to three prespecified alternatives')
    if any(chess.Move.from_uci(u) not in b.legal_moves for u in moves):
        raise ValueError('illegal alternative')
    # Deliberately discard retrospective labels, cheap scores, and any model predictions.
    r['alternatives']=proposed
    return r,b

def material(board,side):
    return sum(v*(len(board.pieces(p,side))-len(board.pieces(p,not side))) for p,v in VALUES.items())
def king_ring(board,side):
    k=board.king(not side)
    return sum(bool(board.attackers_mask(side,s)) for s in chess.scan_forward(chess.BB_KING_ATTACKS[k])) if k is not None else 0
def interval(cp,lower=False,upper=False):
    if lower and upper:return None,None
    return (None if upper else cp,None if lower else cp)

def search(engine,b,nodes,depth,root=None):
    info=engine.analyse(b,chess.engine.Limit(nodes=nodes,depth=depth),game=object(),
                        root_moves=[chess.Move.from_uci(root)] if root is not None else None)
    if not info.get('pv') or (root is not None and info['pv'][0].uci()!=root):
        raise ValueError('engine returned empty or misaligned PV')
    side=b.turn
    native=info['score']
    score=native.pov(side)
    val=score.score(mate_score=MATE_CP)
    if val is None: raise ValueError('engine returned no score')
    lower,upper=bool(info.get('lowerbound')),bool(info.get('upperbound'))
    if native.turn!=side: lower,upper=upper,lower
    lo,hi=interval(val,lower,upper)
    bb=b.copy(stack=True)
    traj={}
    material0=material(b,side)
    for j,m in enumerate(info['pv'][:max(HORIZONS)],1):
        if m not in bb.legal_moves: raise ValueError('engine returned an illegal PV continuation')
        bb.push(m)
        if j in HORIZONS:
            traj[str(j)]={'material_delta_cp':material(bb,side)-material0,'actor_king_ring':king_ring(bb,side),
                          'opponent_king_ring':king_ring(bb,not side)}
    return dict(pick=info['pv'][0].uci(),reply=info['pv'][1].uci() if len(info['pv'])>1 else None,
                cp=val,mate=score.mate(),cp_interval={'lo':lo,'hi':hi},
                lowerbound=lower,upperbound=upper,
                nodes=info.get('nodes'),depth=info.get('depth'),trajectory=traj)

def regret(pool,move):
    """Interval for best tested root move minus this move, guaranteeing nonnegative regret."""
    ours=pool[move]['cp_interval']
    others=[x['cp_interval'] for u,x in pool.items() if u!=move]
    if not others: return {'lo':0,'hi':0}
    lower=[x['lo'] for x in others if x['lo'] is not None]
    lo=max(0,max(lower)-ours['hi']) if lower and ours['hi'] is not None else 0
    hi=(max(0,max(x['hi'] for x in others)-ours['lo'])
        if ours['lo'] is not None and all(x['hi'] is not None for x in others) else None)
    return {'lo':lo,'hi':hi}

def label(move,budget_data):
    sides=[x['forced'][move] for x in budget_data.values()]
    regrets=[x['regret'][move] for x in budget_data.values()]
    missing={str(h):any(str(h) not in x['trajectory'] for x in sides) for h in HORIZONS}
    loss={}
    for h in HORIZONS:
        k=str(h)
        loss[k]=None if missing[k] else [x['trajectory'][k]['material_delta_cp'] for x in sides]
    both_risk=lambda h:loss[str(h)] is not None and max(loss[str(h)])<=-RISK_CP
    no_risk=lambda h:loss[str(h)] is not None and min(loss[str(h)])>-RISK_CP
    stable4=both_risk(2) and both_risk(4)
    stable6=stable4 and both_risk(6)
    same_reply=sides[0]['reply'] is not None and sides[0]['reply']==sides[1]['reply']
    same_material=all(v is not None and abs(v[0]-v[1])<=100 for h,v in loss.items() if h in ('2','4'))
    stable_defense=same_reply or same_material
    strongly_viable=all(x['hi'] is not None and x['hi']<=VIABLE_CP for x in regrets)
    strongly_refuted=all(x['lo']>=REFUTED_CP for x in regrets)
    reasons=[]
    if any(missing[h] for h in ('2','4')): reasons.append('short_pv_h4')
    if missing['6']: reasons.append('short_pv_h6')
    if any(x['hi'] is None for x in regrets): reasons.append('one_sided_regret')
    if any(v is not None and ((v[0]<=-RISK_CP)!=(v[1]<=-RISK_CP)) for v in loss.values()):
        reasons.append('material_disagrees_across_budgets')
    if not stable_defense: reasons.append('defensive_lines_disagree')
    if not strongly_viable and not strongly_refuted: reasons.append('quality_interval_inconclusive')
    if stable4 and stable_defense and strongly_viable:
        state='viable_material_risk'
    elif stable4 and stable_defense and strongly_refuted:
        state='refuted_material_risk'
    elif no_risk(2) and no_risk(4):
        state='not_material_risk'
    else:
        state='uncertain'
    # Six-ply compensation is explicitly separate from the primary four-ply label.
    quality='viable' if strongly_viable else 'refuted' if strongly_refuted else 'uncertain'
    return dict(label=state,quality=quality,regret=regrets,material_delta_by_horizon=loss,
                same_reply=same_reply,stable_defense=stable_defense,
                stable_material_loss_h4=stable4,stable_material_loss_h6=stable6,
                compensation_h4=state=='viable_material_risk',
                compensation_h6=state=='viable_material_risk' and stable6,
                censoring=reasons)

def evaluate_case(engine,r,b,budgets):
    free={name:search(engine,b,n,d) for name,n,d in budgets}
    designated=[x['move'] for x in r['alternatives']]
    pool=sorted(set(designated)|{res['pick'] for res in free.values()})
    out={}
    for name,n,d in budgets:
        forced={m:search(engine,b,n,d,m) for m in pool}
        out[name]={'unrestricted':free[name],'forced':forced,'regret':{m:regret(forced,m) for m in designated}}
    return {'id':r['id'],'game_id':r['game_id'],'split':r['split'],'ply':r['ply'],
            'input_fingerprint':fp(r),'alternatives':{m:label(m,out)|{'kind':a['kind']} for m,a in zip(designated,r['alternatives'],strict=True)},
            'budgets':out}

def run(a):
    binary_sha=digest(a.stockfish)
    if binary_sha!=STOCKFISH_SHA: raise ValueError('unexpected evaluator binary SHA-256')
    source=digest(a.fixtures)
    if a.fixture_sha256 and source!=a.fixture_sha256:raise ValueError('fixtures do not match frozen fingerprint')
    if a.lo_nodes<1 or a.hi_nodes<a.lo_nodes or a.max_fixtures<1:raise ValueError('invalid finite budget')
    checks=[validate(json.loads(line)) for line in a.fixtures.read_text().splitlines() if line.strip()]
    ids=[r['id'] for r,b in checks]
    if not 0<len(ids)<=a.max_fixtures or len(ids)!=len(set(ids)):
        raise ValueError('empty, duplicate, or larger-than-predeclared fixture panel')
    budgets=(('low',a.lo_nodes,10),('high',a.hi_nodes,14))
    a.out.mkdir(exist_ok=True,parents=True)
    p=a.out/'adjudications.jsonl';tmp=None
    data=[]
    try:
        with chess.engine.SimpleEngine.popen_uci(a.stockfish,timeout=12) as e:
            e.configure({'Threads':1,'Hash':16,'UCI_ShowWDL':False})
            e_id=e.id
            with tempfile.NamedTemporaryFile(dir=a.out,delete=False) as out:
                tmp=Path(out.name)
                for i,(r,b) in enumerate(checks):
                    q=evaluate_case(e,r,b,budgets);data.append(q)
                    out.write(payload(q)+b'\n')
                    if i%10==0:print('adjudicated',i+1,len(checks),flush=True)
        tmp.replace(p)
    finally:
        if tmp:tmp.unlink(missing_ok=True)
    labels=Counter(); quality=Counter(); censored=Counter(); by_split={}; by_kind={}
    for r in data:
        for v in r['alternatives'].values():
            labels[v['label']]+=1;quality[v['quality']]+=1;censored.update(v['censoring'])
            by_split.setdefault(r['split'],Counter())[v['label']]+=1
            by_kind.setdefault(v['kind'],Counter())[v['label']]+=1
    rep=dict(
        figures={'fixtures':len(data),'games':len({r['game_id'] for r in data}),'designated_moves':sum(labels.values())},
        fixture_sha256=source,stockfish_sha256=binary_sha,adjudication_sha256=digest(p),engine=e_id,
        budgets=[{'name':name,'requested_nodes':n,'max_depth':d,'threads':1,'hash_mb':16} for name,n,d in budgets],
        definitions={'root_pool':'prespecified legal candidate moves plus the distinct low/high unrestricted preferred roots, re-searched individually at both budgets',
                     'risk':'current-to-PV material drops >=200cp at 2+4 plies under both budgets',
                     'viable':'all regret upper bounds <=60 engine cp',
                     'refuted':'all regret lower bounds >=150 engine cp',
                     'stable_defense':'same first reply or both material trajectories differ by no more than 100cp at plies 2+4',
                     'confidence':'within evaluated candidate/root pool only; finite-depth chess-engine bounds not proof or true statistical confidence'},
        labels=labels,quality=quality,censoring=censored,by_split=by_split,by_kind=by_kind)
    (a.out/'report.json').write_text(json.dumps(rep,indent=2,allow_nan=False)+'\n')

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    for n in ('fixtures','stockfish','out'):a.add_argument('--'+n,type=Path,required=True)
    a.add_argument('--fixture-sha256')
    a.add_argument('--lo-nodes',type=int,default=3000);a.add_argument('--hi-nodes',type=int,default=15000)
    a.add_argument('--max-fixtures',type=int,default=100)
    run(a.parse_args())
