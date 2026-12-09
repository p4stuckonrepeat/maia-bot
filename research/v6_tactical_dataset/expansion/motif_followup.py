"""Prespecified larger development-only motif check, reusing unchanged exact baseline rows."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
from research.v6_tactical_dataset import adjudicate as oracle
from research.v6_tactical_dataset.expansion.verify_motifs import run_chunk, summary
from research.v6_tactical_dataset.expansion.release import index, read, aligned, path_allowed

def main():
    q=argparse.ArgumentParser(description=__doc__)
    for n in ('base-fixtures','base-referee','wide-fixtures','wide-report','stockfish','out'):
        q.add_argument('--'+n,type=Path,required=True)
    a=q.parse_args()
    for p in (a.base_fixtures,a.base_referee,a.wide_fixtures,a.out):path_allowed(p)
    baseref=a.base_referee/'engine-motifs.jsonl'
    report=json.loads((a.base_referee/'report.json').read_text())
    wr=json.loads(a.wide_report.read_text())
    if (oracle.digest(a.base_fixtures)!=report['source_sha256'] or oracle.digest(baseref)!=report['results_sha256'] or
        oracle.digest(a.wide_fixtures)!=wr['cases_sha256'] or oracle.digest(a.stockfish)!=oracle.STOCKFISH_SHA):
        raise ValueError('input or engine digest mismatch')
    b=index(read(a.base_fixtures));br=index(read(baseref));w=index(read(a.wide_fixtures))
    if set(b)!=set(br) or not set(b)<set(w) or {r['split'] for r in w.values()}!={'development'}:
        raise ValueError('expected strict superset of validated development cases')
    for k in b:aligned(w[k],br[k])
    new={k:v for k,v in w.items() if k not in b}
    if not 1<=len(new)<=270:raise ValueError('additional motif budget exceeded')
    a.out.mkdir(parents=True,exist_ok=False)
    fixture=a.out/'motifs-development.jsonl'
    with fixture.open('xb') as f:
        for r in new.values():f.write(oracle.payload(r)+b'\n')
    p=list(new.values())
    with ProcessPoolExecutor(max_workers=2) as pool:
        parts=list(pool.map(run_chunk,[(a.stockfish,p[::2]),(a.stockfish,p[1::2])]))
    verdict=index([r for rows in parts for r in rows])
    if set(new)!=set(verdict):raise ValueError('incomplete supplemental adjudication')
    trace=a.out/'engine-motifs.jsonl'
    with trace.open('xb') as f:
        for k,r in verdict.items():
            aligned(new[k],r);f.write(oracle.payload(r)+b'\n')
    roles={}
    for k,r in w.items():
        for label in r['selection_labels']:roles.setdefault(label,[]).append(k)
    j=br|verdict
    o={'reused_cases':len(b),'new_cases':len(new),'combined_cases':len(w),
       'source_sha256':oracle.digest(fixture),'results_sha256':oracle.digest(trace),
       'wide_fixture_sha256':oracle.digest(a.wide_fixtures),'by_category':summary(w,j,roles),
       'additional_only':summary(new,verdict,{k:[x for x in ids if x in new] for k,ids in roles.items()}),
       'scope':'Development expansion; identical causal bases re-used, same fixed 12K/60K and label rules; no qualification'}
    (a.out/'report.json').write_text(json.dumps(o,indent=2)+'\n')
    print(o,flush=True)
if __name__=='__main__':main()
