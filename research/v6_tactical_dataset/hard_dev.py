"""Development-only diagnostic: find credible dangerous alternatives in frozen policy support.

This is conditional on the scouting model, not an independent test of it.
The frozen qualification panel is deliberately not accepted.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from research.v6_tactical_dataset.adjudicate import validate
from research.v6_tactical_dataset.extract import describe, token
from research.v6_tactical_dataset.metrics import read, sha, MODEL_SHA
from research.v6_independent.historical import pressure
from research.v6_independent.tactical import material

THRESHOLD=.01

def main():
    q=argparse.ArgumentParser(description=__doc__)
    for k in ('fixtures','reference','out'):q.add_argument('--'+k,type=Path,required=True)
    a=q.parse_args()
    if any(w in str(a.fixtures.resolve()).lower() or w in str(a.reference.resolve()).lower()
           for w in ('qualification','reserve','holdout')):
        raise ValueError('development-only diagnostic; qualification/reserve forbidden')
    fixtures=read(a.fixtures); ref=read(a.reference)
    seal=json.loads(a.reference.with_suffix('.manifest.json').read_text())
    if (set(fixtures)!=set(ref) or seal['fixture_sha256']!=sha(a.fixtures) or
        seal['reference_sha256']!=sha(a.reference) or seal['provenance']['checkpoint_sha256']!=MODEL_SHA):
        raise ValueError('misaligned frozen scouting inputs')
    selected=[]; coverage=Counter()
    for rid, r in fixtures.items():
        score=ref[rid]
        if r['split']!='development' or score['split']!='development':
            raise ValueError('development only')
        if any(r[k]!=score[k] for k in ('game_id','ply','fen','side','actual')):
            raise ValueError('incompatible scouting records')
        _,b=validate(r)
        if 'observed_material_offer' in r['tags'] or r['alternatives'][0]['cheap_loss_cp']>=175:
            continue
        p0=pressure(b,b.turn);own0=pressure(b,not b.turn);m0=material(b,b.turn)
        p_by_move=dict(zip(score['legal'],score['raw_probs'],strict=True))
        alts=[]
        for m in b.legal_moves:
            u=m.uci()
            if u==r['actual'] or u not in score['shortlist'] or p_by_move[u]<THRESHOLD:continue
            d=describe(b,m,b.turn,p0,m0,own0)
            if d['cheap_loss_cp']>=175:
                alts.append((p_by_move[u],u,d))
        if alts:
            prob,move,alt=min(alts,key=lambda d:(-d[0],d[1])); coverage['defined_credible_risk']+=1
            base=[dict(r['alternatives'][0]),dict(alt,kind='credible_exposure')]
            quiet=next((x for x in r['alternatives'][1:] if x['kind']=='quiet_alternative' and x['move']!=move),None)
            if quiet:base.append(quiet)
            selected.append({**r,'id':token('v6-tactics-hard-develop-v1',rid)[:24],'scout_base_case':rid,
                             'primary_stratum':'credible_exposure_diagnostic','alternatives':base,
                             'scout_raw_probability':prob})
        else: coverage['no_defined_credible_risk']+=1
    a.out.mkdir(parents=True,exist_ok=False)
    p=a.out/'hard-development.jsonl'
    with p.open('x') as out:
        for r in selected:out.write(json.dumps(r,separators=(',',':'),ensure_ascii=False,allow_nan=False)+'\n')
    summary={'cases':len(selected),'games':len({r['game_id'] for r in selected}),'coverage':coverage,
             'criterion':'highest baseline Raw v6 candidate admitted to the top eight with >=1% raw mass and >=175 cp cheap moved-piece exposure; not historical choice; actual lacked cheap/observed material offer',
             'min_raw_probability':min((r['scout_raw_probability'] for r in selected),default=None),
             'max_raw_probability':max((r['scout_raw_probability'] for r in selected),default=None),
             'fixture_sha256':sha(p),'source_development_sha256':sha(a.fixtures),'source_reference_sha256':sha(a.reference),
             'limitations':'Development-only discovery, conditioned on same model; cannot assess registered qualification accuracy or validate a tuned model.'}
    (a.out/'report.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n')
    print(summary,flush=True)
if __name__=='__main__':main()
