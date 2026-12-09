"""Measure multi-horizon outcomes of observed historical continuations, offline."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import numpy as np
from chess import pgn
from tal.protocol import game_id
from research.v6_independent.historical import material,pressure
from research.v6_independent.split_guard import digest,games,identify,RESULTS

HORIZONS=(2,4,8,16)
ARMS=('policy_raw_maia','policy_no_book')
METRICS=('durable_initiative','quiet_delayed_preparation','persistent_deficit','pressure_while_deficit')

def tags(b, moves, limits=HORIZONS):
    actor=b.turn
    pre_material=material(b,actor)-material(b,not actor)
    pre_pressure=pressure(b,actor)
    p=b.copy(stack=True)
    ds={}; pr={}
    quiet=bool(moves) and not (b.is_capture(moves[0]) or b.gives_check(moves[0]) or moves[0].promotion)
    for i,m in enumerate(moves[:max(limits)],1):
        p.push(m)
        if i in (set(limits)|{1,2,4}):
            ds[i]=material(p,actor)-material(p,not actor)-pre_material
            pr[i]=pressure(p,actor)-pre_pressure
    result={}
    for h in limits:
        if h not in ds:continue
        obs=[t for t in limits if t<=h]
        init=all(pr[t]>=2 for t in obs)
        deficit=all(ds[t]<=-2 for t in obs)
        result[h]={'durable_initiative':init,
                   'quiet_delayed_preparation':bool(quiet and pr[1]<2 and h>=4 and all(pr[t]>=2 for t in obs if t>=4)),
                   'persistent_deficit':deficit,
                   'pressure_while_deficit':init and deficit}
    return result

def summarize(rs):
    d={}
    for h in HORIZONS:
        observed=[r for r in rs if h in r['tags']]
        at={}
        for tag in METRICS:
            if h<4 and tag=='quiet_delayed_preparation':continue
            positive=[r for r in observed if r['tags'][h][tag]]
            group=defaultdict(list)
            for r in positive:group[r['game']].append(r)
            stats={k:sum(r[k] for r in positive) for k in ARMS}
            ci=None
            if len(group)>=4:
                vals=np.array([[sum(r[ARMS[1]]-r[ARMS[0]] for r in cases),len(cases)]
                    for cases in group.values()])
                boots=vals[np.random.default_rng(62510+h).integers(len(vals),size=(3000,len(vals)))].sum(1)
                ci=np.quantile(boots[:,0]/boots[:,1],[.025,.975]).tolist()
            at[tag]={'positive':len(positive),'games_with_positive':len(group),'exact_matches':stats,
                     'styled_minus_raw_game_ci95':ci,'support':'exploratory' if len(group)>=8 else 'insufficient'}
        d[str(h)]={'eligible':len(observed),'right_censored':len(rs)-len(observed),'tags':at}
    return d

def main():
    q=argparse.ArgumentParser(description=__doc__)
    for key in ('pgn','manifest','predictions','out'):q.add_argument('--'+key,type=Path,required=True)
    a=q.parse_args()
    man=json.loads(a.manifest.read_text())
    if (digest(a.pgn)!=man['historical_test_pgn_sha256'] or
        any(x in str(a.pgn.resolve()).casefold() for x in ('reserve','showcase'))):
        raise ValueError('only a verified screened historical cohort is allowed')
    selected={}
    for line in a.predictions.read_text().splitlines():
        r=json.loads(line); k=(r['game'],r['ply'])
        if k in selected:raise ValueError('duplicate historical prediction')
        selected[k]=r
    joined=set(); rows=[]; expected=[x['id'] for x in man['game_provenance']]; seen=[]
    with a.pgn.open(encoding='utf-8') as f:
        for g in games(f):
            record=identify(g)
            if not record or g.errors or g.headers['Result'] not in RESULTS:
                raise ValueError('non-completed source game')
            identifier=game_id(record);seen.append(identifier);b=g.board()
            moves=list(g.mainline_moves())
            for i,m in enumerate(moves):
                k=identifier,i
                if k in selected:
                    joined.add(k);r=selected[k]
                    if (m.uci()!=r['historical'] or b.turn!=record['tal'] or
                        any(arm not in r or r[arm] not in {a.uci() for a in b.legal_moves} for arm in ARMS)):
                        raise ValueError('historical move/policy join differs')
                    if r['phase']=='middlegame' and r['source']=='model' and not b.is_check():
                        rows.append({'game':identifier,'tags':tags(b,moves[i:]),
                            **{k:int(r[k]==r['historical']) for k in ARMS}})
                b.push(m)
    if seen!=expected or joined!=set(selected):raise ValueError('historical score manifest or prediction join differs')
    result={'method':'model choices fixed before this audit; only actual recorded continuation evaluated',
            'pgn_sha256':digest(a.pgn),'prediction_rows_sha256':digest(a.predictions),
            'cohort_nonbook_noncheck_middlegame':len(rows),'games':len({r['game'] for r in rows}),
            'by_horizon_ply_including_tal_move':summarize(rows),
            'thresholds':'pressure >=2 extra attack links in opponent king ring; deficit >=2 material points below pre-move balance; all required sampled hops through horizon.',
            'limits':['Nature of exposure not inferred; this does not evaluate counterfactual lines, soundness or causal tactical intent.',
                      'Quiet delayed preparation excludes immediate pressure gain, uses h=4 onward and requires a quiet lead.',
                      'Short games are right-censored, never negative. Rate requires explicit observed eligible denominator.']}
    with a.out.open('x') as out:json.dump(result,out,indent=2,allow_nan=False);out.write('\n')
if __name__=='__main__':main()
