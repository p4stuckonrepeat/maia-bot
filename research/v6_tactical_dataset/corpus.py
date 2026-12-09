"""Fresh-to-v6 nonreserve score cohort, with event/prefix-disjoint qualification."""
from __future__ import annotations
import argparse,collections,hashlib,json,re,unicodedata
from pathlib import Path
import numpy as np
import chess
import chess.pgn
from tal.protocol import game_id
from research.v6_independent.split_guard import ARCHIVE,SPLIT,RESULTS,classifier_inputs,digest,games,identify

PHASE5_TRAIN='1db05b51ea79716c2b6a864b979433f825a333107dc2aa899c47361853ad2235'
ROLES=('development','evaluation')
PRIOR_FILES=('screen-membership.json','dev-membership.json','external-membership.json',
             'tactical_authenticated.json','tactical_external.json')
SAFE_HEADERS=('Event','Site','Date','Round','White','Black','Result','WhiteElo','BlackElo','ECO')
def h(s):return hashlib.sha256(s.encode()).hexdigest()
def norm(s):return ''.join(c for c in unicodedata.normalize('NFKD',s).casefold() if c.isascii() and c.isalnum())
def month_year(g):
    y=g.headers['Date'][:4]
    return int(y) if y.isdigit() else None
def event(g,y):
    return norm(g.headers['Event'])+'|'+norm(g.headers['Site'])+'|'+str(y)
def siteyear(g,y):
    return norm(g.headers['Site'])+'|'+str(y)
def write_pgn(rows,p):
    with p.open('x',encoding='utf-8') as f:
        for r in rows:
            g=chess.pgn.Game(headers={k:v for k,v in r['headers'].items() if k in SAFE_HEADERS})
            n=g
            for u in r['moves']:n=n.add_variation(chess.Move.from_uci(u))
            print(g.accept(chess.pgn.StringExporter(headers=True,variations=False,comments=False)),file=f,end='\n\n')
def legal(g):
    b=g.board()
    if g.errors or g.headers.get('Result') not in RESULTS or b.fen()!=chess.STARTING_FEN:return False
    for m in g.mainline_moves():
        if m not in b.legal_moves:return False
        b.push(m)
    o=b.outcome(claim_draw=False)
    return o is None or o.result()==g.headers['Result']
def result(g,c):
    return 'draw' if g.headers['Result']=='1/2-1/2' else 'win' if (g.headers['Result']=='1-0')==c else 'loss'
def read_known(evidence):
    ids=set();counts={}
    for name in PRIOR_FILES:
        p=evidence/name
        d=json.loads(p.read_text())
        take={r['id'] for r in d.get('game_provenance',[])}|{r['game_id'] for r in d.get('fixtures',[])}
        counts[name]={'sha256':digest(p),'game_ids':len(take)}
        ids.update(take)
    return ids,counts
def partition_rows(rows,n):
    # All rows with same site/year OR same first 24 plies stay in one role.
    parent=list(range(len(rows))); sky={};sp={}
    def root(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]];i=parent[i]
        return i
    for i,r in enumerate(rows):
        for v,d in [(r['siteyear'],sky),(r['moves'][:24],sp)]:
            j=d.setdefault(v,i);parent[root(i)]=root(j)
    cells=collections.defaultdict(list)
    for i,r in enumerate(rows):cells[root(i)].append(r)
    pack=sorted(cells.values(),key=lambda g:min(x['id'] for x in g))
    rng=np.random.default_rng(998217)
    # Metadata-only balance. Use a single fixed seed and hash rank; no positions
    # or predictions enter balancing or capacity checks.
    allkeys=sorted({(r['era'],r['outcome'],r['color']) for r in rows})
    groups={k:j for j,k in enumerate(allkeys)}
    index=np.zeros((len(pack),len(groups)),dtype=int)
    for i,g in enumerate(pack):
        for r in g:index[i,groups[r['era'],r['outcome'],r['color']]]+=1
    # Distinct cells within one role, exactly matched count between roles.
    best=None
    for _ in range(6500):
        ids=rng.permutation(len(pack)); sides=[ids[:len(ids)//2],ids[len(ids)//2:]]
        cap=np.minimum(*[index[x].sum(0) for x in sides])
        objective=(min(n,int(cap.sum())),int((cap>0).sum()),int(cap.sum()))
        if best is None or objective>best[0]:best=objective,sides,cap
    assert best is not None
    alloc=np.zeros(len(groups),dtype=int); cap=best[2]
    while alloc.sum()<n and (alloc<cap).any():
        for j in range(len(cap)):
            if alloc.sum()<n and alloc[j]<cap[j]:alloc[j]+=1
    out={}
    for role,which in zip(ROLES,best[1]):
        grouped=collections.defaultdict(list)
        for i in which:
            for r in pack[i]:grouped[groups[r['era'],r['outcome'],r['color']]].append(r)
        out[role]=sorted((r for j,nn in enumerate(alloc) for r in sorted(grouped[j],key=lambda t:h('v6-tactics-2026-12-09:'+t['id']))[:nn]),
                         key=lambda r:h('v6-role-order:'+r['id']))
    return out,dict((str(k),int(alloc[v])) for k,v in groups.items() if alloc[v])

def run(archive,phase5,evidence,out,n):
    role=phase5/'train.pgn'
    if any('reserve' in str(p).lower() for p in (archive,role,evidence,out)):raise ValueError('reserve paths are forbidden')
    if digest(role)!=PHASE5_TRAIN:raise ValueError('unpinned Phase5 train source')
    train,dev,test,prior=classifier_inputs(archive)
    prior_ids, provenance=read_known(evidence)
    eligible={game_id(g) for g in test}-{game_id(g) for g in prior}-prior_ids
    excluded=train+dev+prior+[g for g in test if game_id(g) in prior_ids]
    exclude_seqs={tuple(g['moves']) for g in excluded}
    excluded_prefix40={v[:40] for v in exclude_seqs if len(v)>=40}
    excluded_short={v for v in exclude_seqs if len(v)<40}
    prefix12={tuple(g['moves'][:12]) for g in train if len(g['moves'])>=12}
    # Block prior historical eval events by names from authenticated manifests;
    # phase5 event disjointness already excludes other permitted roles.
    prior_event_keys=set()
    for f in PRIOR_FILES[:3]:
        d=json.loads((evidence/f).read_text())
        for r in d['game_provenance']:
            prior_event_keys.add('|'.join((norm(r.get('event','')), norm(r.get('site','')),str(r.get('year','')))))
    rows=[]; declines=collections.Counter(); seen=set()
    with role.open(encoding='utf-8') as f:
        for g in games(f):
            v=identify(g)
            if v is None or not legal(g):declines['not_verified_completed_standard']+=1;continue
            gid=game_id(v);ms=tuple(v['moves']); yr=month_year(g)
            if gid in prior_ids:declines['prior_v6_fixture']+=1;continue
            if gid not in eligible:declines['not_fresh_v2_test']+=1;continue
            if len(ms)<40:declines['under_40_plies']+=1;continue
            if ms in exclude_seqs or ms[:40] in excluded_prefix40 or any(ms[:len(k)]==k for k in excluded_short):
                declines['v2_finetuning_or_prior_alias']+=1;continue
            if not yr or not norm(g.headers['Site']) or not norm(g.headers['Event']):declines['event_site_date_unknown']+=1;continue
            ev=event(g,yr)
            if ev in prior_event_keys:declines['v6_fixture_event']+=1;continue
            if gid in seen:raise ValueError('duplicate Phase5 authenticated source')
            seen.add(gid)
            rows.append(dict(id=gid,moves=ms,headers=dict(g.headers),year=yr,era=yr//10,color='white' if v['tal'] else 'black',
                             outcome=result(g,v['tal']),event=ev,siteyear=siteyear(g,yr),shares_12ply_v2_train=ms[:12] in prefix12))
    outrows,cells=partition_rows(rows,n)
    for f in ('id','event','siteyear'):
        assert not {r[f] for r in outrows[ROLES[0]]}&{r[f] for r in outrows[ROLES[1]]}
    assert not {r['moves'][:24] for r in outrows[ROLES[0]]}&{r['moves'][:24] for r in outrows[ROLES[1]]}
    if not all(outrows.values()):raise ValueError('no matched split')
    out.mkdir(exist_ok=False,parents=True)
    spec={'archive_url':'https://www.pgnmentor.com/players/Tal.zip','archive_sha256':ARCHIVE,'phase5_source_role':'train',
          'phase5_source_sha256':PHASE5_TRAIN,'v2_split_fingerprint':SPLIT,'v2_split_sizes':[len(train),len(dev),len(test)],
          'prior_published_test_games_excluded':len(prior),'prior_fixtures':provenance,'eligible_games':len(rows),
          'requested_games_per_role':n,'exclusions':declines,'matched_cells_decade_outcome_color':cells,
          'parts':{},'method':'Only pinned Phase5 train scores; exact original v2 test minus published benchmark subset and prior v6 fixtures. Phase5 reserve never read or in routed input. Partition once with fixed metadata-only balance: site-year and first 24 UCI plies cannot split across roles. Match decade, Tal result and color counts exactly. No outputs or scores used to choose games.',
          'limits':['Earlier Phase5 training or diagnostic use does not imply untouched by prior v7 studies.',
                    'Pretraining exposure outside known original v2 fine-tuning archive cannot be certified.',
                    'Book JSON may contain exact/transposed FEN keys, irrespective of game split; report them separately.',
                    'No random inference, prose annotations, model choices or final-reserve scores in corpus creation.',
                    'Public manifest gives aggregates and hashes only; freeze locally kept membership before development.']}
    local={}
    for name,rr in outrows.items():
        dest=out/(name+'.pgn'); write_pgn(rr,dest)
        spec['parts'][name]={'file':dest.name,'sha256':digest(dest),'games':len(rr),
            'event_groups':len({r['event'] for r in rr}),'site_year_groups':len({r['siteyear'] for r in rr}),
            'year_range':[min(r['year'] for r in rr),max(r['year'] for r in rr)],
            'outcomes':dict(collections.Counter(r['outcome'] for r in rr)),
            'colors':dict(collections.Counter(r['color'] for r in rr)),
            'known_v2_training_12ply_prefix':sum(r['shares_12ply_v2_train'] for r in rr)}
        if name=='development':local[name]=[{k:v for k,v in r.items() if k not in ('moves','headers')} for r in rr]
    (out/'manifest.json').write_text(json.dumps(spec,indent=2)+'\n')
    (out/'development-membership.json').write_text(json.dumps(local,indent=2)+'\n')
    print(json.dumps({'eligible':len(rows),'parts':spec['parts']},indent=2))
def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ('archive','phase5','evidence','out'):a.add_argument('--'+n,required=True,type=Path)
    a.add_argument('--games-per-role',type=int,default=24)
    q=a.parse_args()
    if q.games_per_role<5:a.error('games-per-role must be at least five')
    run(q.archive,q.phase5,q.evidence,q.out,q.games_per_role)
if __name__=='__main__':main()
