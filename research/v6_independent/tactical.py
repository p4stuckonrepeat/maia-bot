"""Offline-only tactical adjudication for recorded Tal games and frozen policy picks."""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
from itertools import islice
import json
from pathlib import Path
import random

import chess
import chess.engine
import chess.pgn
import numpy as np

AUTH_CORPUS_SHA='9912147e8d1e4e27ef0a91875b92073c5f2a96698a4705f86a6949eca9b1b527'
EXT_CORPUS_SHA='bda8680648b2912ef9e5fc435574314e956c29010f95b6b8ba7706f7b4a40da9'
MANIFEST_SHA={
    AUTH_CORPUS_SHA:'5e0fa2e820451b7f9d9e719f29ac5c4129721d88fa005623ff6c17d04233a9e1',
    EXT_CORPUS_SHA:'7f9969ba349586e9395583d56d84a7bf3af7b48d044d8ed94fbb551ab20342f9',
}
STOCKFISH_SHA='7fecbc0b26454b62be5e3b237b58dc5666401b56e520aeb1b0bf8f53fa8f2ef3'
SEED=3731
CP_SCALE=1500
PIECES={chess.KNIGHT:300,chess.BISHOP:320,chess.ROOK:500,chess.QUEEN:900,chess.PAWN:100}

def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def games(path):
    with path.open() as f:
        while g:=chess.pgn.read_game(f):
            if g.errors or g.headers['Result'] not in ('1-0','0-1','1/2-1/2'):
                raise ValueError('completed legal games required')
            yield g

def material(board,side):
    return sum(v*(len(board.pieces(p,side))-len(board.pieces(p,not side))) for p,v in PIECES.items())

def ring(board,side):
    k=board.king(not side)
    return sum(bool(board.attackers_mask(side,s)) for s in chess.scan_forward(chess.BB_KING_ATTACKS[k])) if k is not None else 0

def phase(b):
    major_minor=sum(PIECES[p]*len(b.pieces(p,c)) for p in (2,3,4,5) for c in chess.COLORS)
    return 'endgame' if major_minor<=2600 else 'middlegame'

def pressured(b):
    us=b.turn
    # Observable board-geometry surrogate, not proof of a forced tactic.
    return b.is_check() or any(
        b.attackers_mask(not us,s) and not b.attackers_mask(us,s)
        for k in (chess.ROOK,chess.QUEEN) for s in b.pieces(k,us))

def zwischenzug(b,move,continuation):
    """Retrospective intermediate-check/recapture pattern; not a claim of tactical necessity."""
    if not b.move_stack or not (b.gives_check(move) or b.is_capture(move)): return False
    now=b.copy(stack=True); prev=now.pop()
    if not now.is_capture(prev) or now.is_en_passant(prev) or move.to_square==prev.to_square: return False
    if len(continuation)<3: return False
    now=b.copy(stack=True)
    for i,m in enumerate(continuation[:5]):
        if i%2==0 and i>0 and m.to_square==prev.to_square and now.is_capture(m): return True
        now.push(m)
    return False

def validate_source(pgn,manifest):
    """Require exact PGN and sidecar, plus manifest identities, before evaluation."""
    digest=sha(pgn)
    if digest not in MANIFEST_SHA or manifest is None or sha(manifest)!=MANIFEST_SHA[digest]:
        raise ValueError('authenticated/external tactical input requires its pinned --manifest; reserve rejected')
    doc=json.loads(manifest.read_text())
    if doc['historical_test_pgn_sha256']!=digest: raise ValueError('manifest PGN digest mismatch')
    from tal.protocol import game_id
    from research.v6_independent.split_guard import identify
    ids=[game_id(identify(g)) for g in games(pgn)]
    if not ids or len(ids)!=doc['eligible_games'] or ids!=[g['id'] for g in doc['game_provenance']]:
        raise ValueError('manifest tactical cohort identity mismatch')
    return MANIFEST_SHA[digest]

def rows(path):
    digest=sha(path)
    if digest not in MANIFEST_SHA: raise ValueError('screen PGN hash mismatch')
    selected=[]; supplements=[]
    first,last={AUTH_CORPUS_SHA:(1,7),EXT_CORPUS_SHA:(1,16)}[digest]
    for ordinal,g in enumerate(islice(games(path),first-1,last),first):
        names=[g.headers[k].split(',')[0].strip().lower() for k in ('White','Black')]
        if names.count('tal')!=1: raise ValueError('Tal side missing or ambiguous')
        side=names[0]=='tal'; moves=list(g.mainline_moves())
        gid=hashlib.sha256(' '.join(m.uci() for m in moves).encode()).hexdigest()
        b=g.board(); local=[]
        for ply,m in enumerate(moves):
            if b.turn==side and ply>=24 and b.legal_moves.count()>1:
                local.append(dict(game_id=gid,game_ordinal=ordinal,ply=ply,history=[u.uci() for u in b.move_stack],
                       fen=b.fen(),moves=sorted(u.uci() for u in b.legal_moves),actual=m.uci(),phase=phase(b),
                       check=b.is_check(),defensive_proxy=pressured(b),
                       historical_intermediate_recapture_proxy=zwischenzug(b,m,moves[ply:]),
                       source_headers={k:g.headers[k] for k in ('Event','Site','Date','Round','White','Black','Result')}))
            b.push(m)
        for ph in ('middlegame','endgame'):
            eligible=[r for r in local if r['phase']==ph]
            if eligible:
                pick=random.Random(f'{SEED}:{gid}:{ph}').choice(eligible)
                selected.append(pick|{'panel':'main'})
        supplements.extend(r for r in local if r['historical_intermediate_recapture_proxy'] or r['check'])
    keys={(r['game_id'],r['ply']) for r in selected}
    eligible=[r for r in supplements if (r['game_id'],r['ply']) not in keys]
    # Enrichment is explicitly separate in the report, never a frequency estimator.
    for predicate,cap in (('historical_intermediate_recapture_proxy',8),('check',8)):
        used=set()
        for r in random.Random(f'{SEED}:{predicate}').sample(eligible,len(eligible)):
            if r[predicate] and r['game_id'] not in used and (r['game_id'],r['ply']) not in keys:
                used.add(r['game_id']);keys.add((r['game_id'],r['ply']));selected.append(r|{'panel':'enriched'})
                if len(used)==cap: break
    return selected

def get_board(r):
    b=chess.Board()
    for u in r['history']: b.push_uci(u)
    if b.fen()!=r['fen'] or sorted(m.uci() for m in b.legal_moves)!=r['moves']:
        raise ValueError('causal board differs from score')
    return b

def score_model(cases,dest,checkpoint,threads):
    from research.v6_independent.model import load
    p=load(checkpoint_path=checkpoint,threads=threads,strength='master',mode='review',style=True,book=True)
    with dest.open('w',buffering=1) as f:
        for i,r in enumerate(cases):
            b=get_board(r)
            p.book=True
            raw=p.raw_probs(b)
            if set(raw)!=set(r['moves']): raise ValueError('raw legal move support drift')
            actual=p.choose(b);book=p.in_book(b)
            p.book=False
            style=p.choose(b)
            raw_pick=min(raw,key=lambda u:(-raw[u],u))
            rec={k:r[k] for k in ('game_id','ply','fen','moves','actual')}
            rec.update(picks={'raw_maia':raw_pick,'v6_style_bookfree':style,'v6_review':actual},
                       book=bool(book),actual_raw_probability=raw[r['actual']])
            f.write(json.dumps(rec,separators=(',',':'))+'\n')
            if i%8==0:print('policy choices fixed',i+1,len(cases),flush=True)

def eval_engine(e,b,nodes,maxdepth,move=None):
    info=e.analyse(b,chess.engine.Limit(nodes=nodes,depth=maxdepth),game=object(),
                   root_moves=[chess.Move.from_uci(move)] if move else None)
    if not info.get('pv') or (move and info['pv'][0].uci()!=move): raise ValueError('engine PV mismatch')
    view=info['score'].pov(b.turn)
    val=view.score(mate_score=4500)
    bb=b.copy(stack=True); traj={}; side=b.turn
    for i,m in enumerate(info['pv'][:8],1):
        bb.push(m)
        if i in (1,2,4,6,8): traj[str(i)]={'material':material(bb,side),'ring':ring(bb,side)}
    return dict(pick=info['pv'][0].uci(),reply=info['pv'][1].uci() if len(info['pv'])>1 else None,
                cp=max(-CP_SCALE,min(CP_SCALE,val)),mate=view.mate(),depth=info.get('depth'),nodes=info.get('nodes'),
                bound=bool(info.get('lowerbound') or info.get('upperbound')),trajectory=traj)

def load_picks(path,cases):
    expected={(r['game_id'],r['ply']):r for r in cases};found={}
    for s in path.read_text().splitlines():
        p=json.loads(s)
        key=(p.get('game_id',p.get('game')),p['ply'])
        if key not in expected: continue
        r=expected[key]
        if key in found or any(p.get(n,r[n])!=r[n] for n in ('fen','moves','actual')):
            raise ValueError('policy/case alignment mismatch')
        if 'picks' in p: choices=p['picks']
        else:
            choices={k.removesuffix('_logits'):r['moves'][int(np.argmax(v))]
                     for k,v in p.items() if k.endswith('_logits')}
        if not choices or any(m not in r['moves'] for m in choices.values()):
            raise ValueError('no valid policy choice on a required row')
        found[key]=choices
    if set(found)!=set(expected):
        raise ValueError(f'policy cache coverage {len(found)}/{len(expected)}')
    counts={tuple(sorted(s)) for s in found.values()}
    if len(counts)!=1: raise ValueError('policies not aligned across required cases')
    return found

def adjudicate_case(engine,r,picks,budgets):
    board=get_board(r)
    selected=dict(picks)|{'historical_tal':r['actual']}
    evaluations={}
    for name,n,d in budgets:
        free=eval_engine(engine,board,n,d)
        forced={m:eval_engine(engine,board,n,d,m) for m in sorted(set(selected.values())|{free['pick']})}
        best=max(p['cp'] for p in forced.values())
        evaluations[name]={'unrestricted':free,'candidates':forced,'best_restricted_cp':best,
                           'regret_by_policy':{k:best-forced[m]['cp'] for k,m in selected.items()}}
    result={}
    orig=material(board,board.turn)
    for key,u in selected.items():
        lo=evaluations['low']['candidates'][u]; hi=evaluations['high']['candidates'][u]
        a=evaluations['low']['regret_by_policy'][key]; b=evaluations['high']['regret_by_policy'][key]
        reliable=not (lo['bound'] or hi['bound'])
        same_defense=bool(lo['reply'] and lo['reply']==hi['reply'])
        tl,th=lo['trajectory'],hi['trajectory']
        h4='4' in tl and '4' in th
        h6='6' in tl and '6' in th
        persistent=h4 and all(t['2']['material']<=orig-200 and t['4']['material']<=orig-200 for t in (tl,th))
        sustainable=h6 and all(t['6']['material']<=orig-200 for t in (tl,th))
        result[key]=dict(move=u,regret_low=a,regret_high=b,budget_concordance=reliable,
                         both_ge_150=reliable and min(a,b)>=150,both_le_60=reliable and max(a,b)<=60,
                         reply_agreement=same_defense,plies4=h4,plies6=h6,
                         stable_loss_h4=bool(persistent),stable_loss_h6=bool(sustainable and persistent),
                         compensation_h4=bool(reliable and persistent and max(a,b)<=60),
                         compensation_h6=bool(reliable and sustainable and persistent and max(a,b)<=60))
    return r|{'scores':result,'engine':evaluations}

def game_ci(rows,x):
    if not rows:return None
    d=defaultdict(list)
    for r,v in zip(rows,x,strict=True):d[r['game_id']].append(v)
    v=np.asarray([(sum(a),len(a)) for a in d.values()])
    if len(v)<4:return None
    rng=np.random.default_rng(SEED)
    z=v[rng.integers(len(v),size=(4000,len(v)))].sum(1)
    return np.quantile(z[:,0]/z[:,1],[.025,.975]).tolist()

def summarize(rows,reference):
    policies=list(rows[0]['scores'])
    slices={'main':lambda r:r['panel']=='main','middlegame':lambda r:r['phase']=='middlegame' and r['panel']=='main',
            'endgame':lambda r:r['phase']=='endgame' and r['panel']=='main','defensive':lambda r:r['defensive_proxy'],
            'in_check':lambda r:r['check'],'zwischenzug_proxy':lambda r:r['historical_intermediate_recapture_proxy']}
    groups={}
    for n,pred in slices.items():
        rr=[r for r in rows if pred(r)]
        gg=len({r['game_id'] for r in rr})
        d={'n':len(rr),'games':gg,'support':'exploratory' if gg>=8 else 'insufficient'}
        if rr:
            d['policies']={}
            for arm in policies:
                ss=[r['scores'][arm] for r in rr]
                s=dict(exact=sum(v['move']==r['actual'] for r,v in zip(rr,ss)),both_ge_150=sum(v['both_ge_150'] for v in ss),
                       both_le_60=sum(v['both_le_60'] for v in ss),engine_bound_rows=sum(not v['budget_concordance'] for v in ss),
                       mean_regret_high=float(np.mean([v['regret_high'] for v in ss])),
                       defensive_reply_agreement=sum(v['reply_agreement'] for v in ss),
                       pv_support_at_four=sum(v['plies4'] for v in ss),pv_support_at_six=sum(v['plies6'] for v in ss),
                       stable_loss_h4=sum(v['stable_loss_h4'] for v in ss),stable_loss_h6=sum(v['stable_loss_h6'] for v in ss),
                       compensation_h4=sum(v['compensation_h4'] for v in ss),compensation_h6=sum(v['compensation_h6'] for v in ss))
                if arm!=reference and gg>=4:
                    delta=[v['regret_high']-r['scores'][reference]['regret_high'] for r,v in zip(rr,ss)]
                    s['paired_regret_delta']=dict(mean=float(np.mean(delta)),game_bootstrap95=game_ci(rr,delta))
                d['policies'][arm]=s
        groups[n]=d
    return groups

def main(a):
    manifest_sha=validate_source(a.pgn,a.manifest)
    selected=rows(a.pgn)
    a.out.mkdir(exist_ok=True,parents=True)
    cases=a.out/'tactical_cases.jsonl'
    cases.write_text(''.join(json.dumps(r,separators=(',',':'))+'\n' for r in selected))
    if a.prepare_only:
        print(len(selected),'offline cases',sum(r['panel']=='main' for r in selected),'main',flush=True);return
    if a.score_model:
        a.picks=a.out/'tactical_policy_picks.jsonl'
        score_model(selected,a.picks,a.checkpoint,a.threads)
        if not a.stockfish: return
    if not a.stockfish or not a.picks or sha(a.stockfish)!=STOCKFISH_SHA: raise ValueError('picks and pinned evaluator required')
    scored=load_picks(a.picks,selected)
    if a.reference not in next(iter(scored.values())): raise ValueError('unknown paired reference')
    budgets=(('low',a.low,10),('high',a.high,14))
    with chess.engine.SimpleEngine.popen_uci(a.stockfish,timeout=10) as e:
        e.configure({'Threads':1,'Hash':16,'UCI_ShowWDL':False})
        results=[]
        out=a.out/'tactical_verdicts.jsonl'
        with out.open('w',buffering=1) as f:
            for i,r in enumerate(selected):
                q=adjudicate_case(e,r,scored[r['game_id'],r['ply']],budgets)
                f.write(json.dumps(q,separators=(',',':'))+'\n')
                results.append(q)
                if i%8==0:print('adjudicated',i+1,len(selected),flush=True)
        identification=e.id
    report=dict(method='two independent bounded Stockfish calls per fixed move, plus unrestricted comparator at each budget; never used by selector',
                regret='best restricted root cp among frozen moves, actual Tal and unrestricted engine candidate; cap ±1500cp incl mates. Not oracle error.',
                compensation='material loss >=200cp from pre-move at 2+4 (and 6) PV plies under both budgets, with both regrets <=60cp; heuristic, not Tal intent',
                sample='deterministic 1 nonforced Tal decision per phase per complete game with ply>=24; separate check/retrospective recapture enrichment',
                seed=SEED,source_sha256=sha(a.pgn),manifest_sha256=manifest_sha,case_sha256=sha(cases),policy_sha256=sha(a.picks),stockfish_sha256=sha(a.stockfish),
                cohort={AUTH_CORPUS_SHA:'authenticated v2 test intersection',EXT_CORPUS_SHA:'external curated games screened against PGN Mentor; upstream overlap unknown'}[sha(a.pgn)],
                engine=identification,budgets=[{'name':k,'nodes':n,'maxdepth':d} for k,n,d in budgets],reference=a.reference,
                groups=summarize(results,a.reference),verdict_sha256=sha(out))
    (a.out/'tactical_report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for x in ('pgn','out','stockfish','picks'):p.add_argument('--'+x,type=Path,required=x in ('pgn','out'))
    p.add_argument('--manifest',type=Path,required=True)
    p.add_argument('--prepare-only',action='store_true');p.add_argument('--low',type=int,default=3000);p.add_argument('--high',type=int,default=15000)
    p.add_argument('--reference',default='v6_review');p.add_argument('--score-model',action='store_true')
    p.add_argument('--checkpoint',type=Path);p.add_argument('--threads',type=int,default=2)
    main(p.parse_args())
