"""Model- and engine-blind case mining from a hash-verified completed-game cohort."""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import chess
import chess.pgn
from tal.protocol import game_id
from research.v6_independent.split_guard import identify, RESULTS, digest
from research.v6_independent.tactical import material, ring, zwischenzug
from research.v6_independent.historical import pressure

HORIZONS=(1,2,4,8,12,16)
MAIN_TAGS=('observed_material_offer','quiet_preparation','defensive_resource',
           'zwischenzug_pattern','multi_move_combination','opponent_counterattack',
           'declined_risk','ordinary_quiet_control')
MIN_PLY=24
TARGET_PER_ROLE=60
MAX_PER_GAME=3
BOOK_SHA='ec8664918f3302c9c47cda7789b71f233578ff2c63a3c614a0536ec32e2f5a1b'
VALUE={1:100,2:300,3:320,4:500,5:900,6:0}

def token(*a):
    return hashlib.sha256(':'.join(map(str,a)).encode()).hexdigest()

def position_key(b):
    return ' '.join(b.fen().split()[:4])

def is_capture_on(b,m,s):
    if not b.is_capture(m): return False
    if not b.is_en_passant(m):return m.to_square==s
    return (m.to_square-8 if b.turn else m.to_square+8)==s

def recapture_cp(b, color, target, original, after):
    """Risk proxy: one opponent taking moved piece, best immediate legal recapture.

    Purely material, not search and not a soundness judgement.
    """
    worst=0
    for rv in b.generate_legal_captures():
        if not is_capture_on(b,rv,target):continue
        loss=VALUE.get(b.piece_type_at(target),0)
        b.push(rv)
        try:
            recover=max((VALUE.get(b.piece_type_at(r.to_square),100 if b.is_en_passant(r) else 0)
                         for r in b.generate_legal_captures() if is_capture_on(b,r,rv.to_square)),default=0)
            worst=max(worst,original-(after-loss+recover))
        finally:b.pop()
    return worst

def describe(b,m,actor,p0,m0,own0):
    forcing=b.gives_check(m);capture=b.is_capture(m)
    taken=VALUE.get(b.piece_type_at(m.to_square),100 if b.is_en_passant(m) else 0)
    promotion=VALUE.get(m.promotion,100)-100 if m.promotion else 0
    moved=VALUE.get(m.promotion or b.piece_type_at(m.from_square),0)
    # Large defended trades are not automatically offers. Only inspect the
    # moved piece and compare against the pre-move balance.
    b.push(m)
    try:
        inc=pressure(b,actor)-p0
        relief=own0-pressure(b,not actor)
        after=m0+taken+promotion
        loss=recapture_cp(b,actor,m.to_square,m0,after) if moved>=taken+promotion+175 else 0
        return dict(check=forcing,capture=capture,quiet=not forcing and not capture and not m.promotion,
                    delta_pressure=inc,defense_relief=relief,cheap_loss_cp=int(loss),move=m.uci())
    finally:b.pop()

def trajectory(b,moves,p0,m0,own0):
    now=b.copy(stack=False); c=b.turn; points={}; moves=tuple(moves[:max(HORIZONS)])
    actor_forcing=0; opponent_forcing=0
    for j,m in enumerate(moves,1):
        forcing=now.gives_check(m) or now.is_capture(m) and VALUE.get(now.piece_type_at(m.to_square),100)>=300
        if j<=6:
            actor_forcing+=int(j%2==1 and forcing)
            opponent_forcing+=int(j%2==0 and forcing)
        now.push(m)
        if j in HORIZONS:
            points[str(j)]=dict(delta_material_cp=material(now,c)-m0,delta_king_pressure=pressure(now,c)-p0,
                delta_opponent_pressure=pressure(now,not c)-own0,opponent_king_ring_covered=ring(now,c))
    return dict(horizons=points,actor_forcing_in_first6=actor_forcing,opponent_forcing_in_first6=opponent_forcing,
                historical_uci=[m.uci() for m in moves],right_censored=[i for i in HORIZONS if str(i) not in points])

def labels(b,actual,line,obs,own0):
    t=[]; z=obs['horizons']
    if z.get('2',{}).get('delta_material_cp',0)<=-175 and (
        actual['cheap_loss_cp']>=175 or actual['check'] or actual['delta_pressure']>=1):
        t.append('observed_material_offer')
    if actual['quiet'] and abs(z['1']['delta_material_cp'])<100 and z['1']['delta_king_pressure']<2 and (
        z.get('4',{}).get('delta_king_pressure',0)>=2 or z.get('8',{}).get('delta_king_pressure',0)>=3):
        t.append('quiet_preparation')
    if b.is_check() or own0>=3 and actual['defense_relief']>=2:
        t.append('defensive_resource')
    if zwischenzug(b,line[0],line):
        t.append('zwischenzug_pattern')
    if all(str(i) in z for i in (4,8)) and obs['actor_forcing_in_first6']>=2 and (
        max(abs(z['4']['delta_material_cp']),abs(z['8']['delta_material_cp']))>=175 or z['4']['delta_king_pressure']>=3):
        t.append('multi_move_combination')
    if actual['delta_pressure']>=1 and obs['opponent_forcing_in_first6']>=1 and (
        z.get('4',{}).get('delta_opponent_pressure',0)>=2 or z.get('8',{}).get('delta_opponent_pressure',0)>=2):
        t.append('opponent_counterattack')
    return t

def fixture_at(gid,role,b,moves):
    c=b.turn;p0=pressure(b,c); own0=pressure(b,not c); m0=material(b,c)
    actual=describe(b,moves[0],c,p0,m0,own0)
    observed=trajectory(b,moves,p0,m0,own0)
    tags=labels(b,actual,moves,observed,own0)
    # Opposite-on-purpose candidates: actual history, independently selected
    # apparent attacking offer, and quiet/recapture comparator where available.
    alt=[describe(b,m,c,p0,m0,own0) for m in b.legal_moves if m!=moves[0]]
    risk=[a for a in alt if a['cheap_loss_cp']>=175 and (a['check'] or a['delta_pressure']>=2)]
    risk.sort(key=lambda a:(-int(a['check']),-a['delta_pressure'],a['cheap_loss_cp'],a['move']))
    quiet=[a for a in alt if a['quiet'] and a['cheap_loss_cp']<175]
    quiet.sort(key=lambda a:(-a['defense_relief'],-a['delta_pressure'],a['move']))
    if risk and actual['cheap_loss_cp']<175 and 'observed_material_offer' not in tags:
        tags.append('declined_risk')
    if not tags and actual['quiet'] and actual['cheap_loss_cp']<175:
        tags.append('ordinary_quiet_control')
    if not tags:return None
    alternatives=[dict(actual,kind='historical')]
    if risk:alternatives.append(dict(risk[0],kind='tempting_offer'))
    if quiet:alternatives.append(dict(quiet[0],kind='quiet_alternative'))
    elif len(alternatives)<3 and alt:
        safe=sorted(alt,key=lambda a:(a['cheap_loss_cp'],-a['defense_relief'],a['move']))
        fallback=next((x for x in safe if x['move'] not in {r['move'] for r in alternatives}),None)
        if fallback:alternatives.append(dict(fallback,kind='low_exposure_alternative'))
    if len(alternatives)<2:return None
    ply=b.ply()
    return dict(id=token('tal-v6-tactical-v1',gid,ply)[:24],game_id=gid,split=role,ply=ply,
        history=[m.uci() for m in b.move_stack],fen=b.fen(),side='white' if c else 'black',actual=actual['move'],
        alternatives=alternatives,tags=tags,motifs={'actor_pressure':p0,'opponent_pressure':own0,'in_check':b.is_check(),
            'legal_moves':b.legal_moves.count(),'material_balance_cp':m0},observed=observed)

def rows_from_game(g,role,book):
    r=identify(g)
    if r is None or g.errors or g.headers['Result'] not in RESULTS or g.board().fen()!=chess.STARTING_FEN:
        raise ValueError('standard legal completed Tal score required')
    b=g.board();ms=list(g.mainline_moves());gid=game_id(r);out=[];book_skips=0
    for i,m in enumerate(ms):
        if b.turn==r['tal'] and i>=MIN_PLY and b.legal_moves.count()>=3 and not b.is_game_over():
            counts=book['white' if b.turn else 'black'].get(position_key(b),{})
            if any(n>0 and chess.Move.from_uci(u) in b.legal_moves for u,n in counts.items()):
                book_skips+=1
            else:
                x=fixture_at(gid,role,b,ms[i:])
                if x:
                    x['metadata']={'event':g.headers['Event'],'site':g.headers['Site'],
                        'year':g.headers['Date'][:4],'opponent':g.headers['Black' if r['tal'] else 'White'],
                        'source_result':g.headers['Result']}
                    out.append(x)
        b.push(m)
    result=b.outcome(claim_draw=False)
    if result and result.result()!=g.headers['Result']:raise ValueError('source result mismatch')
    return gid,out,book_skips

def select(rs,limit,blocked):
    by=defaultdict(list)
    for r in rs:
        for t in r['tags']:by[t].append(r)
    for t in MAIN_TAGS:
        by[t].sort(key=lambda r:token('v6-tactics-strata-v1',t,r['id']))
    used=set(); per_game=Counter(); prim=Counter(); result=[]
    # Cycling the fixed order prevents common attacking motifs displacing rare resources.
    while len(result)<limit:
        progressed=False
        for t in MAIN_TAGS:
            if len(result)>=limit:break
            while by[t]:
                r=by[t].pop(0);key=' '.join(r['fen'].split()[:4])
                if r['id'] in used or key in blocked or per_game[r['game_id']]>=MAX_PER_GAME:continue
                result.append({**r,'primary_stratum':t})
                per_game[r['game_id']]+=1;prim[t]+=1;used.add(r['id']);blocked.add(key)
                progressed=True;break
        if not progressed:break
    return result,dict(prim)

def sources(path):
    m=json.loads(path.read_text())
    if not isinstance(m.get('parts'),dict) or not m['parts']:raise ValueError('missing corpus roles')
    aliases={'dev':'development','development':'development','eval':'qualification','evaluation':'qualification','qualification':'qualification'}
    for role,info in m['parts'].items():
        if role not in aliases:raise ValueError('unsupported corpus role (reserve not allowed)')
        name=info.get('file') or info.get('pgn') or f'{role}.pgn'
        if name!=Path(name).name or 'reserve' in str((path.parent/name).resolve()).lower():
            raise ValueError('unexpected corpus path')
        p=path.parent/name
        expected=info.get('sha256') or info.get('pgn_sha256')
        if digest(p)!=expected:raise ValueError('unverified corpus file')
        yield aliases[role],p,info['games']

def main():
    q=argparse.ArgumentParser(description=__doc__)
    for n in ('corpus','book','out'):q.add_argument('--'+n,type=Path,required=True)
    q.add_argument('--limit-per-role',type=int,default=TARGET_PER_ROLE)
    a=q.parse_args()
    if not 8<=a.limit_per_role<=80: raise ValueError('bounded per-role fixture quota')
    if digest(a.book)!=BOOK_SHA:raise ValueError('unexpected v6 book checksum')
    book=json.loads(a.book.read_text())
    a.out.mkdir(parents=True,exist_ok=False)
    seen=set();blocked=set();report={}
    for role,path,size in sorted(sources(a.corpus)):
        cand=[];book_skips=0;ids=[]
        with path.open(encoding='utf-8-sig') as f:
            while (g:=chess.pgn.read_game(f)) is not None:
                gid,rows,skips=rows_from_game(g,role,book)
                if gid in seen:raise ValueError('split game reuse')
                ids.append(gid);seen.add(gid);cand.extend(rows);book_skips+=skips
        if size!=len(ids):raise ValueError('manifest game count mismatch')
        chosen,primary=select(cand,a.limit_per_role,blocked)
        file=a.out/(role+'.jsonl')
        with file.open('x') as out:
            for r in chosen:out.write(json.dumps(r,separators=(',',':'),ensure_ascii=False,allow_nan=False)+'\n')
        report[role]={'source_sha256':digest(path),'source_games':len(ids),'cases':len(chosen),
                       'fixture_games':len({r['game_id'] for r in chosen}),
                       'book_positions_excluded':book_skips,'eligible_motif_positions':len(cand),
                       'primary_strata':primary,'multi_label_counts':dict(Counter(t for r in chosen for t in r['tags'])),
                       'alternate_kinds':dict(Counter(a['kind'] for r in chosen for a in r['alternatives'])),
                       'sha256':digest(file)}
        print(role,report[role],flush=True)
    (a.out/'extraction.json').write_text(json.dumps({'manifest_sha256':digest(a.corpus),'roles':report},indent=2)+'\n')

if __name__=='__main__':main()
