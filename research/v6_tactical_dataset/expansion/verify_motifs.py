"""Fixed deeper engine cross-check for already observed development-only motifs."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path

import chess.engine
from research.v6_tactical_dataset import adjudicate as oracle

BUDGETS=(('low',12000,10),('high',60000,14))
KINDS={'defensive_resource_followthrough_4_8':'legal_nonrelieving_defense_control',
       'zwischenzug_pattern':'immediate_recapture'}

def token(*a):return hashlib.sha256(':'.join(map(str,a)).encode()).hexdigest()

def select(rows,cap):
    category=defaultdict(list)
    for r in rows:
        for t in r['selection_labels']:category[t].append(r)
    preferred={}
    for k,data in category.items():
        def tier(r):
            matched=any(a['kind']==KINDS.get(k) for a in r['alternatives'])
            long=any(v.get('survives_ply16') is True for v in r['motif_evidence'].values())
            return (-int(matched),-int(long),token('referee-motifs-expand-v1',k,r['id']))
        bins={o:sorted((r for r in data if r['metadata']['source_outcome']==o),key=tier)
              for o in ('loss','draw','win')}
        cycle=('loss','win','draw','win')
        counts=Counter();out=[]
        while len(out)<cap and any(bins.values()):
            for outcome in cycle:
                if len(out)==cap:break
                pile=bins[outcome]
                while pile:
                    row=pile.pop(0)
                    if counts[row['game_id']]<2:
                        counts[row['game_id']]+=1;out.append(row);break
        preferred[k]=[r['id'] for r in out]
    return preferred

def run_chunk(task):
    path,rows=task
    out=[]
    with chess.engine.SimpleEngine.popen_uci(path,timeout=12) as engine:
        engine.configure({'Threads':1,'Hash':16,'UCI_ShowWDL':False})
        for i,r in enumerate(rows):
            causal,b=oracle.validate(r)
            d=oracle.evaluate_case(engine,causal,b,BUDGETS)
            out.append(d)
            if (i+1)%16==0:print(f'verified worker {i+1}/{len(rows)}',flush=True)
    return out

def summary(rows,labels,owners):
    out={}
    for tag,ids in owners.items():
        counter=Counter(); outcomes=defaultdict(Counter)
        comparator_kind=KINDS.get(tag)
        for i in ids:
            r=rows[i];d=labels[i]['alternatives']
            actual=d[r['actual']]; outcome=r['metadata']['source_outcome']
            categories=['evaluated']
            for cat in ('viable','refuted','uncertain'):
                if actual['quality']==cat:categories.append('historical_'+cat)
            selected=next((x for x in d.values() if x['kind']==comparator_kind),None)
            if selected:
                categories.append('specified_comparator_available')
                if actual['quality']=='viable' and selected['quality']=='refuted':
                    categories.append('historical_viable_vs_refuted_comparator')
            for k in categories:
                counter[k]+=1;outcomes[outcome][k]+=1
        out[tag]={'counts':counter,'by_result':outcomes,'comparator':comparator_kind,
                  'games':len({rows[i]['game_id'] for i in ids})}
    return out

def main():
    q=argparse.ArgumentParser(description=__doc__)
    for k in ('fixtures','report','stockfish','out'):q.add_argument('--'+k,type=Path,required=True)
    q.add_argument('--per-category',type=int,default=80)
    q.add_argument('--workers',type=int,default=2)
    a=q.parse_args()
    if not 1<=a.workers<=2 or not 1<=a.per_category<=100:raise ValueError('bounded check only')
    if any(w in str(a.fixtures.resolve()).lower() for w in ('qualification','reserve','holdout')):
        raise ValueError('development only')
    p0=json.loads(a.report.read_text())
    if oracle.digest(a.fixtures)!=p0['cases_sha256'] or oracle.digest(a.stockfish)!=oracle.STOCKFISH_SHA:
        raise ValueError('fixture or engine checksum differs')
    rows=[json.loads(line) for line in a.fixtures.read_text().splitlines()]
    by={r['id']:r for r in rows}
    if not by or len(by)!=len(rows) or {r['split'] for r in rows}!={'development'}:
        raise ValueError('duplicate or protected fixture')
    own=select(rows,a.per_category)
    take=sorted(set(i for ids in own.values() for i in ids))
    a.out.mkdir(parents=True,exist_ok=False)
    plan={'source_sha256':oracle.digest(a.fixtures),'cases_by_category':own,'max_per_category':a.per_category,
          'note':'Fixed stratified engine spot checks on observed motifs, no model input and no qualification.'}
    (a.out/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    groups=[[by[i] for i in take[j::a.workers]] for j in range(a.workers)]
    with ProcessPoolExecutor(max_workers=a.workers) as pool:
        parts=list(pool.map(run_chunk,[(a.stockfish,g) for g in groups]))
    results={r['id']:r for p in parts for r in p}
    if set(results)!=set(take):raise ValueError('incomplete referee run')
    trace=a.out/'engine-motifs.jsonl'
    with trace.open('xb') as f:
        for i in take:f.write(oracle.payload(results[i])+b'\n')
    s={'cases':len(take),'source_sha256':oracle.digest(a.fixtures),'results_sha256':oracle.digest(trace),
       'workers':a.workers,'budgets':BUDGETS,'by_category':summary(by,results,own),
       'limits':'Finite relative viability is not tactical necessity, human appraisal or proof of a historical plan.'}
    (a.out/'report.json').write_text(json.dumps(s,indent=2)+'\n')
    print(s,flush=True)
if __name__=='__main__':main()
