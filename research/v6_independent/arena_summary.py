"""Summarize verified opening clusters without turning capped games into draws."""
import argparse
from collections import defaultdict
from pathlib import Path
import numpy as np
from research.v6_independent import arena

def score_bounds(p):
    return [0.,1.] if p is None else [p,p]

def bootstrap_groups(values, seed=6083, draws=4000):
    a=np.asarray(values,float)
    if a.ndim!=2 or len(a)==0 or a.shape[1]!=2:
        raise ValueError('need one lower/upper interval per opening')
    b=a[np.random.default_rng(seed).integers(len(a),size=(draws,len(a)))].mean(axis=1)
    return dict(observed=[float(i) for i in a.mean(axis=0)],
                lower_endpoint_95=np.quantile(b[:,0],[.025,.975]).tolist(),
                upper_endpoint_95=np.quantile(b[:,1],[.025,.975]).tolist(),
                envelope_95=[float(np.quantile(b[:,0],.025)),float(np.quantile(b[:,1],.975))])

def by_opening(records):
    groups=defaultdict(dict)
    for (opening,color), r in records.items():groups[opening][color]=score_bounds(arena.point(r))
    if any(set(g)!={'white','black'} for g in groups.values()):
        raise ValueError('both colors required')
    return {o:np.array([g[c] for c in ('white','black')]) for o,g in groups.items()}

def main():
    q=argparse.ArgumentParser(description=__doc__)
    q.add_argument('--input',type=Path,required=True)
    q.add_argument('--compare',type=Path)
    q.add_argument('--out',type=Path,required=True)
    a=q.parse_args()
    metadata,records=arena.verify(a.input)
    groups=by_opening(records)
    result={'policy':metadata['policy'],'opponent':metadata['opponent'],'opponent_nodes':metadata['nodes'],
            'opening_pairs':len(groups),'summaries':arena.outcome(records),
            'point_bootstrap':bootstrap_groups([g.mean(0) for g in groups.values()]),
            'interpretation':'Descriptive opening-cluster resampling; the endpoint interval envelope is not a calibrated Elo estimate. A cap is unobserved, [0,1] game points.'}
    if a.compare:
        meta2,rec2=arena.verify(a.compare);g2=by_opening(rec2)
        common=sorted(set(groups)&set(g2))
        if not common:raise ValueError('no matched opening families')
        context=('opponent_sha256','cap','hash_mib','opponent_threads','policy_seed')
        if any(metadata.get(k)!=meta2.get(k) for k in context):
            raise ValueError('incompatible paired fixtures')
        shifts=[np.column_stack((g2[o][:,0]-groups[o][:,1],g2[o][:,1]-groups[o][:,0])).mean(0) for o in common]
        result['compared']={'policy':meta2['policy'],'opponent':meta2['opponent'],'opponent_nodes':meta2['nodes'],
            'shared_opening_pairs':len(common),'score_delta_bootstrap':bootstrap_groups(shifts)}
    arena.write(a.out,result)

if __name__=='__main__':main()
