"""Audit fifth identities against the unchanged Phase6 four-player corpus.

Consumes public score-only PGNs and already-frozen nested event roles. Never
reads the Phase5 reserve, opens no annotation text and never modifies a cohort.
"""
from __future__ import annotations
import argparse,collections,io,json,re
from pathlib import Path
import chess
import chess.pgn
from research.v7_repr_corpus import PLAYERS,PARTS,SAFE_HEADERS,sha,digest,norm,role_name,event_ids,strat
EXTRAS=('Spassky','Korchnoi')
MINS=(60,15,15)
RESULTS={'1-0','0-1','1/2-1/2'}
def surname(x):
    return norm(re.split(r'[, ]',x,1)[0])
def identity(x):
    known=role_name(x)
    if known:return known
    for target,variants in {'Spassky':('spassky','spasski','spasskiy','spasskii','spasskij'),
                           'Korchnoi':('korchnoi','kortchnoi','kortschnoj','kortschnoi','korchnoy','kortsjnoj','korchnoj','korcnoj','kortsjnoi')}.items():
        if surname(x) in variants:return target
    return None

def iter_headers(path):
    # PGN Mentor player collections consist of standard header-started PGNs.
    # Split once to skip unneeded encounters before parsing score or comments.
    raw=path.read_bytes().decode('utf-8-sig',errors='strict')
    for s in re.split(r'(?m)(?=^\[Event )',raw):
        h=dict(re.findall(r'^\[(\w+) "([^"]+)"\]\s*$',s,re.M))
        if h:yield h,s

def parse(path,target,mapping,exclude):
    counts=collections.Counter(); result=[]
    for h,s in iter_headers(path):
        counts['source_games']+=1
        y=h.get('Date','')[:4]
        if not y.isdigit() or not 1961<=int(y)<=1981:continue
        counts['era_games']+=1
        names=h.get('White',''),h.get('Black','')
        ids=[identity(x) for x in names]
        if ids.count(target)!=1:
            counts['ambiguous_target']+=1;continue
        c=ids.index(target)
        if ids[1-c] in {*PLAYERS,*EXTRAS}:
            counts['focal_or_extra_head_to_head']+=1;continue
        gg=chess.pgn.Game(headers=h)
        ev=event_ids(gg,int(y))
        if ev not in mapping:
            counts['not_in_frozen_train_allowlist']+=1;continue
        counts['allowlisted_before_replay']+=1
        g=chess.pgn.read_game(io.StringIO(s))
        if g is None or g.errors or g.headers.get('Result') not in RESULTS or g.board().fen()!=chess.STARTING_FEN:
            counts['invalid_or_unfinished']+=1;continue
        b=g.board(); moves=[]
        for m in g.mainline_moves():
            if m not in b.legal_moves:break
            moves.append(m.uci());b.push(m)
        else:
            if len(moves)<40:
                counts['under_40_plies']+=1;continue
            if (o:=b.outcome(claim_draw=False)) is not None and o.result()!=g.headers['Result']:
                counts['inconsistent_result']+=1;continue
            fields=('WhiteElo','BlackElo')
            el=[int(e) if (e:=h.get(f,'')).isdigit() else None for f in fields]
            result.append({'player':target,'opponent':names[1-c],'color':('white','black')[c],
                           'mover_elo':el[c],'opponent_elo':el[1-c],'mover_elo_missing':el[c] is None,'opponent_elo_missing':el[1-c] is None,
                           'year':int(y),'site':h['Site'],'event':h['Event'],'event_key':ev,'phase5_role':'control',
                           'game_id':digest(' '.join(moves)),'moves':moves,'result':h['Result'],'eco':h.get('ECO')})
            continue
        counts['illegal_mainline']+=1
    order=sorted(result,key=lambda r:(-len(r['moves']),r['game_id']))
    seen=collections.defaultdict(list); final=[]
    for r in order:
        ph=tuple(r['moves'][:24])
        others=seen[ph]+exclude[ph]
        if any(r['moves'][:min(len(r['moves']),len(m))]==m[:min(len(r['moves']),len(m))] for m in others):
            counts['duplicate_or_truncated']+=1;continue
        seen[ph].append(r['moves']);final.append(r)
    counts['verified']+=len(final)
    return final,counts

def overlap_match(frozen,new,mapping,target):
    # Reject all former cohort games playing the fifth candidate, even if archive exact check passed.
    # Re-match common era/color cells without changing the original files.
    pool={p:[r for r in frozen[p] if identity(r['opponent'])!=target] for p in PARTS}
    result={}; stats={}
    for part in PARTS:
        arr=pool[part]+[r for r in new if mapping[r['event_key']]==part]
        groups=collections.defaultdict(list)
        for r in arr: groups[r['player'],strat(r)].append(r)
        cols=sorted({strat(r) for r in arr})
        selected=[]
        pstats={}
        for st in cols:
            cap=min(len(groups[k,st]) for k in (*PLAYERS,target))
            if not cap:continue
            pstats[str(st)]=cap
            for k in (*PLAYERS,target):
                selected.extend(sorted(groups[k,st],key=lambda r:digest('v7-extra:'+r['game_id']))[:cap])
        result[part]=selected
        stats[part]={'eligible_extra_games':sum(r['player']==target for r in arr),
                     'eligible_extra_both_elo':sum(r['player']==target and not r['mover_elo_missing'] and not r['opponent_elo_missing'] for r in arr),
                     'eligible_extra_events':len({r['event_key'] for r in arr if r['player']==target}),
                     'old_focal_vs_fifth_removed':len(frozen[part])-len(pool[part]),
                     'strict_balance_games_per_player':sum(pstats.values()),'supported_era_color':pstats,
                     'strict_balance_both_elo_by_player':{k:sum(r['player']==k and not r['mover_elo_missing'] and not r['opponent_elo_missing'] for r in selected) for k in (*PLAYERS,target)},
                     'strict_balance_events':len({r['event_key'] for r in selected}),
                     'strict_balance_extra_events':len({r['event_key'] for r in selected if r['player']==target})}
    return result,stats

def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--frozen',required=True,type=Path)
    a.add_argument('--raw',required=True,type=Path);a.add_argument('--out',required=True,type=Path)
    z=a.parse_args();z.out.mkdir(exist_ok=True,parents=True)
    m=json.loads((z.frozen/'manifest.json').read_text())
    mapping=m['nested_event_partition']
    frozen={}
    for p in PARTS:
        path=z.frozen/(p+'.jsonl')
        if sha(path)!=m['parts'][p]['jsonl_sha256']:raise ValueError('frozen cohort hash mismatch')
        frozen[p]=[json.loads(s) for s in path.read_text().splitlines()]
    exclusions=collections.defaultdict(list)
    for rs in frozen.values():
        for r in rs:exclusions[tuple(r['moves'][:24])].append(r['moves'])
    report={'source_index':'https://www.pgnmentor.com/files.html','frozen_manifest_sha256':sha(z.frozen/'manifest.json'),
            'requirements':{'strict_match_min_games_per_player':dict(zip(PARTS,MINS)),'strict_match_min_extra_events':2,'min_both_elo_each_player_each_part':5},
            'extras':{},'method':'1961–81, minimum 40 plies, completed legal standard PGNs, exact normalized Event/Site/year on frozen nested event permissions, no focal-player or cross-extra head-to-head. Exclude exact/prefix overlaps with frozen four-player scores and extra duplicates. Strict common cells match 5-year-by-color with unchanged old cohort as pool; no resampling chronology. No annotations or reserve. Additional candidate JSONL only if prespecified count and coverage minimums passed.'}
    for target in EXTRAS:
        src=z.raw/(target+'.pgn')
        new,counts=parse(src,target,mapping,exclusions)
        selected,stats=overlap_match(frozen,new,mapping,target)
        viable=all(stats[p]['strict_balance_games_per_player']>=mn and stats[p]['strict_balance_extra_events']>=2 and min(stats[p]['strict_balance_both_elo_by_player'].values())>=5 for p,mn in zip(PARTS,MINS))
        result={'source_url':f'https://www.pgnmentor.com/players/{target}.zip','source_archive_sha256':sha(z.raw/(target+'.zip')),'source_sha256':sha(src),'counts':counts,'parts':stats,'viable':viable}
        if viable:
            directory=z.out/target.lower();directory.mkdir(exist_ok=True); hashes={}
            for part,rows in selected.items():
                dest=directory/(part+'.jsonl');dest.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf-8')
                hashes[part]=sha(dest)
            result['optional_candidate_sha256']=hashes
        report['extras'][target]=result
    (z.out/'manifest.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({n:{'viable':d['viable'],'sizes':{p:j['strict_balance_games_per_player'] for p,j in d['parts'].items()}} for n,d in report['extras'].items()}))
if __name__=='__main__':main()
