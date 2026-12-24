"""Fit phase residuals on train rows and evaluate held-out paired pacing."""
import json
import sys
import random
from pathlib import Path
import numpy as np
from src.bot import ROOT, TimeModel

def lag(rows, errors):
    pairs = [a['game'] == b['game'] for a,b in zip(rows,rows[1:])]
    return np.corrcoef(errors[:-1][pairs],errors[1:][pairs])[0,1]

def fit(rows, base, old):
    error = np.log([(r['real']+.05)/base for r in rows])-np.array([r['f'] for r in rows])@old['w']
    keys = np.array([TimeModel.bucket(r['phase'],r['clock'],base,r['rec']) for r in rows])
    groups = {}
    for key in sorted(set(keys)):
        # Rapid proxy and recapture strata lacked stable tails in the first replay.
        if base != 60 or key.endswith('1'):
            continue
        values = error[keys==key]
        # Partial pooling keeps sparse endgame samples close to the global fit.
        weight = len(values)/(len(values)+120)
        prior = np.array(old['by_recapture'].get(key[-1],old['resid']))
        local = np.quantile(values,np.linspace(.005,.995,len(prior)))
        groups[key] = (weight*local+(1-weight)*prior).tolist()
    return dict(old,pace_groups=groups,pace_rho=float(lag(rows,error)))

def evaluate(name,path,base):
    with open(path) as f:
        rows=list(map(json.loads,f))
    file=Path(ROOT)/'bots'/name/'time.json'
    old=json.loads(file.read_text())
    for key in ('pace_groups','pace_rho'):
        old.pop(key,None)
    new=fit([r for r in rows if r['train']],base,old)
    test=[r for r in rows if not r['train']]
    print(name,len(test),'decisions, fitted lag',round(new['pace_rho'],3))
    print('median p95 instant_recapture% long% entropy_r residual_lag phase_time_TV sequential_TV')
    features=np.array([r['f'] for r in test])
    prediction=features@old['w']
    phase=np.array([r['phase'] for r in test])
    bins=np.array([0,.003,.01,.025,.05,np.inf])*base
    for model in (None,old,new):
        rng=random.Random(921)
        stats=[]
        hist=[]
        sequences=[]
        for _ in range(50 if model else 1):
            times=[]
            previous=None
            game=None
            for row in test:
                if game!=row['game']:
                    game=row['game']
                    previous=None
                if model:
                    t,previous=TimeModel(model).timed_turn(row['f'],base,row['clock'],rng,row['phase'],previous)
                else:
                    t=row['real']
                times.append(t)
            t=np.array(times)
            rec=features[:,7]>0 if model else np.array([r['rec'] for r in test])
            hist.append(np.concatenate([np.histogram(t[phase==p],bins)[0] for p in ('opening','middle','end')])/len(t))
            residual=np.log((t+.05)/base)-prediction
            # Transition frequency among fast, typical and slow decisions.
            level=np.digitize(residual,[-.5,.5])
            same=[a['game']==b['game'] for a,b in zip(test,test[1:])]
            codes=(level[:-1]*3+level[1:])[same]
            sequences.append(np.bincount(codes,minlength=9)/len(codes))
            stats.append([*np.quantile(t,[.5,.95]),100*np.mean(t[rec]<=.3),100*np.mean(t>base/20),
                          np.corrcoef(t,features[:,6])[0,1],lag(test,np.log((t+.05)/base)-prediction)])
        distribution=np.mean(hist,axis=0)
        sequence=np.mean(sequences,axis=0)
        if not model:
            target_sequence=sequence
            reference=distribution
        print(np.round([*np.mean(stats,axis=0),.5*abs(distribution-reference).sum(),.5*abs(sequence-target_sequence).sum()],4))
    if '--write' in sys.argv:
        file.write_text(json.dumps(new))

if __name__=='__main__':
    evaluate('tal',sys.argv[1],600)
    evaluate('caruana',sys.argv[2],60)
