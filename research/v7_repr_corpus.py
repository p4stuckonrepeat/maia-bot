"""Conservative event-disjoint nested score cohort; never read Phase 5 reserve."""
from __future__ import annotations
import argparse,collections,hashlib,json,re,unicodedata
from pathlib import Path
import numpy as np
import chess
import chess.pgn
from research.unseen_benchmark import read_games,key

PLAYERS=('Tal','Bronstein','Petrosian','Karpov')
PARTS=('train','dev','screen')
TARGET={'train':80,'dev':25,'screen':25}
FILES={'Bronstein':'Bronstein-contrast_pre1982.pgn','Petrosian':'Petrosian-train_pre1982.pgn','Karpov':'Karpov-train_pre1982.pgn'}
SAFE_HEADERS=('Event','Site','Date','Round','White','Black','Result','WhiteElo','BlackElo','ECO')
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()
def norm(s):
    return ''.join(c for c in unicodedata.normalize('NFKD',s).casefold() if c.isascii() and c.isalnum())
def role_name(s):
    p=norm(s.split(',')[0])
    if not p:return None
    if p in ('tal','talm','tals','talsm','talmikhail','mikhailtal','mihailtal','mikhailtals','mihailstals'):return 'Tal'
    for k in PLAYERS[1:]:
        if p in (k.lower(),k.lower()+'david',k.lower()+'tigran',k.lower()+'anatoly'):return k
    return None

def event_ids(g,year):
    e,s=norm(g.headers['Event']),norm(g.headers['Site'])
    if len(e)<2 or len(s)<2:return None
    return '|'.join((e,s,str(year)))

def extract(g,p,origin,exclusions):
    y=g.headers['Date'][:4]
    if not y.isdigit() or not 1961<=int(y)<=1981:return None
    y=int(y);e=event_ids(g,y)
    if e is None:
        exclusions['missing_event_or_site']+=1;return None
    names=(g.headers['White'],g.headers['Black'])
    sides=[i for i,n in enumerate(names) if role_name(n)==p]
    if len(sides)!=1:
        exclusions['unknown_or_ambiguous_mover']+=1;return None
    c=sides[0]
    if role_name(names[1-c]) in PLAYERS:
        exclusions['focal_head_to_head']+=1;return None
    ms=key(g)
    if len(ms)<40:
        exclusions['under_40_plies']+=1;return None
    def rt(c):
        k=g.headers.get(c+'Elo','');return int(k) if k.isdigit() else None
    elo=rt(('White','Black')[c]);opelo=rt(('Black','White')[c])
    return {'player':p,'opponent':names[1-c],'color':('white','black')[c],
            'mover_elo':elo,'opponent_elo':opelo,'mover_elo_missing':elo is None,'opponent_elo_missing':opelo is None,
            'year':y,'site':g.headers['Site'],'event':g.headers['Event'],'event_key':e,'phase5_role':origin,
            'game_id':digest(' '.join(ms)),'moves':ms,'result':g.headers['Result'],
            'eco':g.headers.get('ECO'),'headers':{k:g.headers[k] for k in SAFE_HEADERS if k in g.headers}}

def dedup(rows,excluded):
    groups=collections.defaultdict(list)
    for r in rows:groups[tuple(r['moves'][:24])].append(r)
    result=[]
    for group in groups.values():
        group.sort(key=lambda r:(-len(r['moves']),r['game_id'],r['player']))
        seen=[]
        for r in group:
            u=r['moves']
            if any(r['player']!=x['player'] and u[:min(len(u),len(x['moves']))]==x['moves'][:min(len(u),len(x['moves']))] for x in group):
                excluded[r['player']]['cross_identity_duplicate']+=1;continue
            if any(t[:len(u)]==u for t in seen):
                excluded[r['player']]['same_identity_duplicate_or_truncated']+=1;continue
            seen.append(u);result.append(r)
    return result

def strat(r):return r['year']//5,r['color']
def allocation(rows):
    # Optimize only metadata support, never move labels/features/targets or prior screen.
    groups=collections.defaultdict(list)
    for r in rows:groups[r['event_key']].append(r)
    ev=sorted(groups); strata=sorted({strat(r) for r in rows})
    cube=np.zeros((len(ev),len(strata),len(PLAYERS)),dtype=np.int32)
    for i,e in enumerate(ev):
        for r in groups[e]:cube[i,strata.index(strat(r)),PLAYERS.index(r['player'])]+=1
    rng=np.random.default_rng(551268); best=None
    for _ in range(12000):
        d=rng.permutation(len(ev))
        # Asymmetric event sizes need metadata-only optimization to balance per-player
        # exact era/color cohorts under the frozen event partition.
        ns=int(len(ev)*.54); nd=int(len(ev)*.23)
        pp=(d[:ns],d[ns:ns+nd],d[ns+nd:])
        cs=[cube[i].sum(0).min(1) for i in pp]
        deficits=[max(0,TARGET[p]-int(c.sum())) for p,c in zip(PARTS,cs)]
        coverage=[int((c>0).sum()) for c in cs]
        obj=(-max(deficits),-sum(deficits),min(coverage),sum(coverage),
             sum(min(int(c.sum()),2*TARGET[p]) for p,c in zip(PARTS,cs)))
        if best is None or obj>best[0]:best=obj,pp,cs
    mapping={ev[i]:p for p,ii in zip(PARTS,best[1]) for i in ii}
    selected={}
    for p,cap in zip(PARTS,best[2]):
        alloc=np.zeros(len(strata),dtype=int)
        # Select evenly across era/color cells rather than the largest tournament.
        # Alternate colors within each calendar bin, keeping no SAN/style criterion.
        while alloc.sum()<TARGET[p] and (alloc<cap).any():
            for i in range(len(cap)):
                if alloc.sum()>=TARGET[p]:break
                if alloc[i]<cap[i]:alloc[i]+=1
        chosen=[]
        for st,n in zip(strata,alloc):
            for who in PLAYERS:
                candidates=[r for r in rows if mapping[r['event_key']]==p and r['player']==who and strat(r)==st]
                chosen.extend(sorted(candidates,key=lambda r:digest('v7-repr-v1:'+r['game_id']))[:n])
        selected[p]=sorted(chosen,key=lambda r:(r['player'],r['event_key'],r['game_id']))
    return selected,mapping

def write(out,part,rows):
    p=out/(part+'.jsonl')
    p.write_text(''.join(json.dumps({k:v for k,v in r.items() if k!='headers'},ensure_ascii=False)+'\n' for r in rows),encoding='utf-8')
    path=out/(part+'.pgn')
    with path.open('w',encoding='utf-8') as f:
        for r in rows:
            game=chess.pgn.Game(headers=r['headers']); node=game
            for m in r['moves']:node=node.add_variation(chess.Move.from_uci(m))
            print(game.accept(chess.pgn.StringExporter(headers=True,variations=False,comments=False)),end='\n\n',file=f)
    return {'jsonl_sha256':sha(p),'pgn_sha256':sha(path),
            'event_groups':len({r['event_key'] for r in rows}),'games':dict(collections.Counter(r['player'] for r in rows)),
            'coverage':{p:{'white':sum(r['color']=='white' for r in rows if r['player']==p),
                            'both_elo':sum(r['mover_elo'] is not None and r['opponent_elo'] is not None for r in rows if r['player']==p),
                            'first_moves':dict(collections.Counter(r['moves'][0] for r in rows if r['player']==p))}
                        for p in PLAYERS}}
def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--phase5',required=True,type=Path);a.add_argument('--related',required=True,type=Path)
    a.add_argument('--out',required=True,type=Path);q=a.parse_args()
    prior_paths={p:q.phase5/(p+'.pgn') for p in PARTS}
    prior_manifest=json.loads((q.phase5/'manifest.json').read_text())['parts']
    for p,path in prior_paths.items():
        if sha(path)!=prior_manifest[p]['pgn_sha256']:raise ValueError('Phase 5 permitted split hash mismatch')
    excluded={n:collections.Counter() for n in PLAYERS}
    safe=collections.defaultdict(set); raw=[]
    for p,path in prior_paths.items():
        for g in read_games(path):
            y=g.headers['Date'][:4]
            if y.isdigit() and 1961<=int(y)<=1981 and (event:=event_ids(g,int(y))) is not None:safe[event].add(p)
            if (r:=extract(g,'Tal',p,excluded['Tal'])) is not None:raw.append(r)
    blocked={e for e,p in safe.items() if p!={'train'}}
    keep={e for e,p in safe.items() if p=={'train'}}
    for n,name in FILES.items():
        for g in read_games(q.related/name):
            if (r:=extract(g,n,'control',excluded[n])) is None:continue
            if r['event_key'] not in keep:
                excluded[n]['unallowlisted_prior_train_event']+=1;continue
            raw.append(r)
    rows=dedup(raw,excluded)
    main_rows=[r for r in rows if r['event_key'] in keep and r['phase5_role'] in ('train','control')]
    assert not {r['event_key'] for r in main_rows}&blocked
    selected,mapping=allocation(main_rows)
    q.out.mkdir(exist_ok=True,parents=True)
    split_stats={p:write(q.out,p,selected[p]) for p in PARTS}
    assert len({r['game_id'] for part in selected.values() for r in part})==sum(len(v) for v in selected.values())
    ext={p:write(q.out,'external_tal_'+p,[r for r in rows if r['phase5_role']==p]) for p in ('dev','screen')}
    m={'players':PLAYERS,'era':[1961,1981],'source_hashes':{**{'Tal_'+p:sha(path) for p,path in prior_paths.items()},
                                                         **{n:sha(q.related/file) for n,file in FILES.items()}},
       'nested_event_partition':mapping,'candidate_pool':dict(collections.Counter(r['player'] for r in main_rows)),
       'parts':split_stats,'external_tal_role_unchanged':ext,'excluded':excluded,
       'method':'Only Phase 5 train-allowlisted (normalized Event/Site/year) event groups are eligible for the new nested train/dev/screen. Exclude all focal-player head-to-head games from every source (including Tal as either player), all cross-identity exact/truncated matches, and keep longest same-player duplicate. Never open Phase 5 reserve. Choose split via fixed-seed metadata-only support search, then deterministic hashes; exact same 5-year-by-color support per player within each split. Prior Phase 5 dev/screen Tal games are separate not used for nested fit.',
       'limits':'Nested Phase 5 train holdouts are event-disjoint for this experiment but are not previously-unseen to all earlier Tal studies. Event transliterations and archive omissions cannot be certified. Conditioning all players on tournaments Tal played restricts the estimand and can reduce generalization. No comparative inference against an externally held-out Tal-only sample. Four peers from Soviet-era competition are not nationally representative despite different players and event sites. No annotation or public release.'}
    (q.out/'manifest.json').write_text(json.dumps(m,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps({k:v['games'] for k,v in split_stats.items()}),flush=True)
if __name__=='__main__':main()
