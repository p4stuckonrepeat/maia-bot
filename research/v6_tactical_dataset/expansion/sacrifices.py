"""Development-only observed Tal material offers scored by unchanged adjudication."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path

import chess
import chess.engine
import chess.pgn

from research.v6_tactical_dataset import adjudicate as judge
from research.v6_tactical_dataset.extract import BOOK_SHA, position_key

SEED='tal-v6-development-sacrifice-miner-v1'
MIN_PLY=24
MAX_PER_GAME=3
DEFAULT_BUDGET=540
BUDGETS=(('low',12000,10),('high',60000,14))
OUTCOMES=('loss','win','draw')

def atom(path,data):
    temp=path.with_suffix(path.suffix+'.tmp')
    temp.write_bytes(data);temp.replace(path)
def jsonl_bytes(rows):
    return b''.join(judge.payload(r)+b'\n' for r in rows)

def fen_key(raw):
    parts=raw.strip().split()
    if len(parts)<4 or '/' not in parts[0] or parts[1] not in ('w','b'):
        raise ValueError('bad deny FEN')
    return ' '.join(parts[:4])

def denials(paths):
    fens=set()
    for path in paths:
        raw=path.read_text()
        try: d=json.loads(raw)
        except json.JSONDecodeError:
            d=[]
            for l in raw.splitlines():
                if not l.strip():continue
                try:d.append(json.loads(l))
                except json.JSONDecodeError:d.append(l)
        if isinstance(d,dict):
            d=d.get('fen_keys',d.get('fens',d.get('positions',[d])))
        if not isinstance(d,list):raise ValueError('deny file must contain FEN list/rows')
        for v in d:
            if isinstance(v,dict):v=v.get('fen_key',v.get('fen'))
            if not isinstance(v,str):raise ValueError('deny row missing FEN')
            fens.add(fen_key(v))
    return fens

def games(path):
    with path.open() as f:
        while g:=chess.pgn.read_game(f):
            yield g

def outcome(result,side):
    if result=='1/2-1/2':return 'draw'
    if result in ('1-0','0-1'):return 'win' if (result=='1-0')==side else 'loss'
    return None

def tal_side(g):
    import re
    hits=[c for c,k in ((chess.WHITE,'White'),(chess.BLACK,'Black')) if re.match(r'^Tal\b',g.headers.get(k,''),re.I)]
    return hits[0] if len(hits)==1 else None
def hkey(*s):
    return hashlib.sha256(':'.join(map(str,(SEED,*s))).encode()).hexdigest()

def alternative(b,actual,fid):
    eligible=sorted((m for m in b.legal_moves if m!=actual),key=lambda m:hkey(fid,m.uci()))
    quiet=[m for m in eligible if not b.is_capture(m) and not b.gives_check(m) and not m.promotion]
    return (quiet or eligible)[0] if eligible else None

def membership(path):
    d=json.loads(path.read_text())
    if isinstance(d,dict):d=d['development']
    out={x['id']:set(x['blocked_plies']) for x in d}
    if not out or len(out)!=len(d) or any(type(p) is not int or p<0 for v in out.values() for p in v):
        raise ValueError('bad development membership/blocked plies')
    return out

def mine(path,deny,limit,members,book):
    found=defaultdict(list);reject=Counter();seen_games=set();seen_fens=set();cohort=Counter()
    from tal.protocol import game_id
    for g in games(path):
        reject['games_scanned']+=1
        moves=list(g.mainline_moves()); side=tal_side(g)
        if side is None or g.errors or g.board().fen()!=chess.STARTING_FEN or (result:=outcome(g.headers['Result'],side)) is None:
            reject['invalid_or_not_completed_tal']+=1;continue
        uu=[m.uci() for m in moves]
        gid=game_id({'tal':side,'moves':uu})
        if gid not in members:raise ValueError('PGN game absent from development membership')
        if gid in seen_games:reject['duplicate_game']+=1;continue
        seen_games.add(gid);cohort[result]+=1
        b=g.board(); pos=[]; material=[]
        for ply,m in enumerate(moves):
            if ply in members[gid]:
                if b.turn==side and ply>=MIN_PLY and ply+4<=len(moves):
                    reject['blocked_ply']+=1
                material.append(None)
            else:
                material.append(judge.material(b,side))
                if b.turn==side and ply>=MIN_PLY and ply+4<=len(moves):
                    fk=fen_key(b.fen());pos.append((ply,fk))
            b.push(m)
        material.append(None if len(moves) in members[gid] else judge.material(b,side))
        shortlist=[]
        for ply,fk in pos:
            reject['eligible_tal_turns']+=1
            if fk in deny:reject['denied_fen']+=1;continue
            base=material[ply]; trail={str(i):material[ply+i]-base for i in judge.HORIZONS if ply+i<len(material) and material[ply+i] is not None}
            if '2' not in trail or '4' not in trail:
                reject['quarantined_horizon']+=1;continue
            if not (trail['2']<=-judge.RISK_CP and trail['4']<=-judge.RISK_CP):
                reject['observed_drop_not_sustained_h4']+=1;continue
            shortlist.append((ply,fk,trail))
        if not shortlist: continue
        b=g.board(); byply={p:(fk,t) for p,fk,t in shortlist}
        kept=[]
        for ply,m in enumerate(moves):
            if ply in byply:
                counts=book['white' if b.turn else 'black'].get(position_key(b),{})
                if any(n>0 and chess.Move.from_uci(u) in b.legal_moves for u,n in counts.items()):
                    reject['pinned_book_position']+=1
                    b.push(m)
                    continue
                fk,t=byply[ply]
                # Apply the deny guard before choosing/scoring; dedupe retained board states.
                if fk in seen_fens:reject['duplicate_fen']+=1
                else:
                    fid=hkey(gid,ply)
                    alt=alternative(b,m,fid)
                    if alt is None:reject['forced_only']+=1
                    else:
                        seen_fens.add(fk)
                        fr=dict(id=fid,game_id=gid,split='development',ply=ply,
                           history=uu[:ply],fen=b.fen(),side='white' if side else 'black',actual=m.uci(),
                           alternatives=[{'move':m.uci(),'kind':'historical'},
                                         {'move':alt.uci(),'kind':'deterministic_same_board_control'}],
                           observed={'material_delta_cp':t,'through_six':t.get('6',0)<=-judge.RISK_CP},
                           completed_game_outcome=result,tags=['observed_material_offer'],
                           primary='observed_material_offer',motifs={'observed_material_offer':True})
                        kept.append(fr)
            b.push(m)
        kept.sort(key=lambda r:(not r['observed']['through_six'],hkey(r['id'],'within-game')))
        reject['over_per_game_cap']+=max(0,len(kept)-MAX_PER_GAME)
        found[result].extend(kept[:MAX_PER_GAME])
    if seen_games != set(members):raise ValueError('development membership not exactly covered by PGN')
    for result in OUTCOMES:
        found[result].sort(key=lambda row:(not row['observed']['through_six'],hkey(row['id'],'cohort')))
    # Oversample losses a priori to test costly historical decisions, not actual incidence.
    quota={'loss':limit//2,'win':limit*3//8}
    quota['draw']=limit-sum(quota.values())
    chosen=[r for k in OUTCOMES for r in found[k][:quota[k]]]
    rest=[r for k in OUTCOMES for r in found[k][quota[k]:]]
    rest.sort(key=lambda row:(not row['observed']['through_six'],hkey(row['id'],'redistribute')))
    chosen.extend(rest[:max(0,limit-len(chosen))])
    chosen.sort(key=lambda row:hkey(row['id'],'evaluation-order'))
    return chosen,dict(cohort_games=cohort,rejections=reject,
                       material_mined_before_budget={k:len(found[k]) for k in OUTCOMES},
                       selected_before_evaluation=Counter(r['completed_game_outcome'] for r in chosen),
                       configured_allocations=quota)

def seal(a):
    if judge.digest(a.pgn)!=a.pgn_sha256:raise ValueError('development PGN fingerprint mismatch')
    m=json.loads(a.manifest.read_text())
    p=m['parts']['development']
    if p['sha256']!=a.pgn_sha256 or p['membership_sha256']!=judge.digest(a.membership):raise ValueError('development manifest mismatch')
    if judge.digest(a.book)!=BOOK_SHA:raise ValueError('v6 book checksum mismatch')
    book=json.loads(a.book.read_text())
    deny=denials(a.deny)
    members=membership(a.membership)
    if not deny and not any(members.values()):raise ValueError('both blocked plies and FEN deny list are empty')
    a.out.mkdir(exist_ok=True,parents=True)
    cases,counts=mine(a.pgn,deny,a.limit,members,book)
    if not cases:raise ValueError('no eligible observed material loss cases after deny filtering')
    checks=[judge.validate(r) for r in cases]
    if len({r['id'] for r,b in checks})!=len(checks) or any(fen_key(b.fen()) in deny for r,b in checks):
        raise ValueError('duplicate fixture or deny-list collision')
    for part in range(a.workers):
        atom(a.out/f'sacrifices-fixtures-{part:02}.jsonl',jsonl_bytes(cases[part::a.workers]))
    summary=dict(stage='selectors frozen before machine adjudication',source_sha256=a.pgn_sha256,manifest_sha256=judge.digest(a.manifest),book_sha256=BOOK_SHA,
                 membership_sha256=judge.digest(a.membership),deny_sha256=[judge.digest(p) for p in a.deny],unique_denied_fens=len(deny),rows=len(cases),workers=a.workers,
                 selection=counts,shards=[judge.digest(a.out/f'sacrifices-fixtures-{p:02}.jsonl') for p in range(a.workers)],
                 labels_never_author='machine-only, actual moves are observed; no known match to Tal annotations')
    atom(a.out/'sacrifices-seal.json',judge.payload(summary)+b'\n')
    print('sealed',len(cases),dict(counts['selected_before_evaluation']),flush=True)
    return summary

def score_shard(task):
    index,source,engine_path,output,key=task
    if judge.digest(source)!=key:raise ValueError('fixture shard seal mismatch')
    rows=[json.loads(l) for l in source.read_text().splitlines() if l.strip()]
    partial=output.with_suffix(output.suffix+'.partial')
    prev=output if output.exists() else partial
    done=[]
    if prev.exists():
        for line in prev.read_bytes().splitlines():
            try: done.append(json.loads(line))
            except json.JSONDecodeError: break
        if [q['case_id'] for q in done]!=[r['id'] for r in rows[:len(done)]]:
            raise ValueError('partial case prefix mismatch')
        if len(done)==len(rows) and output.exists():return
        atom(partial,jsonl_bytes(done))
    with chess.engine.SimpleEngine.popen_uci(engine_path,timeout=12) as e:
        e.configure({'Threads':1,'Hash':16,'UCI_ShowWDL':False})
        with partial.open('ab',buffering=0) as f:
            for i,rec in enumerate(rows[len(done):],len(done)):
                r,b=judge.validate(rec)
                out=judge.evaluate_case(e,r,b,BUDGETS)
                v=out['alternatives'][r['actual']]
                q=dict(case_id=r['id'],game_id=r['game_id'],split=r['split'],ply=r['ply'],actual=r['actual'],
                       input_fingerprint=out['input_fingerprint'],completed_game_outcome=rec['completed_game_outcome'],
                       observed_material_delta_cp=rec['observed']['material_delta_cp'],
                       machine_only=True,actual_adjudication=v)
                # Full adjudicator evidence for distinct tested roots stays in local JSONL.
                q['adjudication']=out
                f.write(judge.payload(q)+b'\n')
                if i%20==0:print('worker',index,i+1,len(rows),flush=True)
    partial.replace(output)

def report(a,seal):
    out=[]
    for i in range(seal['workers']):
        p=a.out/f'sacrifices-scored-{i:02}.jsonl'
        out.extend(json.loads(l) for l in p.read_text().splitlines())
    if len(out)!=seal['rows'] or len({r['case_id'] for r in out})!=len(out):
        raise ValueError('adjudication coverage mismatch')
    groups={}; game_by=defaultdict(set)
    limits=Counter()
    for r in out:
        key=r['completed_game_outcome'];v=r['actual_adjudication']
        if v['compensation_h6']: label='viable_compensation_h6'
        elif v['label']=='refuted_material_risk':label='refuted_material_risk_h4'
        elif v['compensation_h4']:label='viable_h4_not_verified_h6'
        else:label=v['label']
        for k in ('all',key):
            stats=groups.setdefault(k,Counter());stats[label]+=1;stats['n']+=1
            game_by[k].add(r['game_id'])
        limits.update(v['censoring'])
    ret=dict(source_sha256=seal['source_sha256'],score_hashes=[judge.digest(a.out/f'sacrifices-scored-{i:02}.jsonl') for i in range(seal['workers'])],
             seal_sha256=judge.digest(a.out/'sacrifices-seal.json'),groups={k:dict(n_games=len(game_by[k]),counts=c) for k,c in groups.items()},
             censoring=limits,budgets=BUDGETS,stockfish_sha256=judge.STOCKFISH_SHA,strict_label_policy='unchanged shared adjudicate; viable h4 must also pass h6 to count as compensation',
             scope='development only, preselected observed >=200 sustained human-line loss. Outcome-stratified stress enrichment, not population prevalence.')
    atom(a.out/'sacrifices-report.json',judge.payload(ret)+b'\n');print(ret['groups'],flush=True)

def main(a):
    if a.workers not in (1,2) or not 1<=a.limit<=1000:raise ValueError('bounded run supports <=2 workers and <=1000 cases')
    if a.score_only:
        all_seal=json.loads((a.out/'sacrifices-seal.json').read_text())
        if all_seal['source_sha256']!=a.pgn_sha256:raise ValueError('rescore seal provenance mismatch')
    else:all_seal=seal(a)
    if a.prepare_only:return
    if not a.stockfish or judge.digest(a.stockfish)!=judge.STOCKFISH_SHA:raise ValueError('pinned Stockfish required')
    todo=[(i,a.out/f'sacrifices-fixtures-{i:02}.jsonl',a.stockfish,a.out/f'sacrifices-scored-{i:02}.jsonl',key)
          for i,key in enumerate(all_seal['shards'])]
    with ProcessPoolExecutor(max_workers=a.workers) as e:list(e.map(score_shard,todo))
    report(a,all_seal)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pgn',type=Path,required=True);p.add_argument('--pgn-sha256',required=True)
    p.add_argument('--membership',type=Path,required=True);p.add_argument('--manifest',type=Path,required=True);p.add_argument('--book',type=Path,required=True);p.add_argument('--deny',type=Path,action='append',default=[])
    p.add_argument('--stockfish',type=Path);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--limit',type=int,default=DEFAULT_BUDGET);p.add_argument('--workers',type=int,default=2)
    p.add_argument('--prepare-only',action='store_true');p.add_argument('--score-only',action='store_true')
    main(p.parse_args())
