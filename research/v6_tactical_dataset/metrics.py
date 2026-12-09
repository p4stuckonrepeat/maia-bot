"""Align frozen history, reference, and blind oracle outputs; publish only aggregates."""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import numpy as np
from research.v6_tactical_dataset.adjudicate import validate, fp

SEED=68211
MODEL_SHA='6981e5fee2be88e83cf161b1e5423c8ae1e21a0044d1c57a572add0546a3be62'

def sha(path):
    with open(path,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def read(path):
    rows=[json.loads(line) for line in path.read_text().splitlines()]
    result={r['id']:r for r in rows}
    if not result or len(result)!=len(rows):raise ValueError('missing or duplicate fixture IDs')
    return result

def pair(a,b):
    if not math.isfinite(a) or not math.isfinite(b):raise ValueError('nonfinite policy values')
    return .5 if a==b else float(a>b)

def paired_stats(rows,values):
    by=defaultdict(list)
    for r,v in zip(rows,values,strict=True): by[r['game_id']].append(v)
    raw=sum(x[0] for x in values);style=sum(x[1] for x in values); n=len(values)
    ci=None
    if len(by)>=4:
        groups=np.array([[sum(s-r for r,s in x),len(x)] for x in by.values()])
        boot=groups[np.random.default_rng(SEED).integers(len(groups),size=(3000,len(groups)))].sum(1)
        ci=np.quantile(boot[:,0]/boot[:,1],[.025,.975]).tolist()
    return {'positions':n,'games':len(by),'raw_sum':raw,'styled_sum':style,
            'raw_rate':raw/n if n else None,'styled_rate':style/n if n else None,
            'styled_minus_raw_game_ci95':ci,'support':'exploratory' if len(by)>=8 else 'insufficient'}

def get_historical_trajectories(rows):
    out={}
    for h in (2,4,8,12,16):
        cuts=[r for r in rows if str(h) in r['observed']['horizons']]
        inc=lambda r,i:r['observed']['horizons'][str(i)]['delta_king_pressure']
        mat=lambda r,i:r['observed']['horizons'][str(i)]['delta_material_cp']
        seen=[i for i in (2,4,8,12,16) if i<=h]
        init=[r for r in cuts if all(inc(r,i)>=2 for i in seen)]
        deficit=[r for r in cuts if all(mat(r,i)<=-200 for i in seen)]
        quiet=[r for r in cuts if h>=4 and r['alternatives'][0]['quiet'] and inc(r,1)<2
               and all(inc(r,i)>=2 for i in seen if i>=4)]
        pressure_deficit=[r for r in deficit if all(inc(r,i)>=2 for i in seen)]
        out[str(h)]={'observed':len(cuts),'censored':len(rows)-len(cuts),
                     'persistent_pressure':len(init),'persistent_deficit':len(deficit),
                     'quiet_delayed_pressure':len(quiet),'pressure_with_deficit':len(pressure_deficit)}
    return out

def compare(fixture,ref,oracle):
    rs=read(fixture); scores=read(ref); verdicts=read(oracle)
    if set(rs)!=set(scores) or set(rs)!=set(verdicts):raise ValueError('different fixture membership')
    refer=json.loads(ref.with_suffix('.manifest.json').read_text())
    adj=json.loads((oracle.parent/'report.json').read_text())
    if (refer['fixture_sha256']!=sha(fixture) or adj['fixture_sha256']!=sha(fixture) or
        refer['reference_sha256']!=sha(ref) or adj['adjudication_sha256']!=sha(oracle) or
        refer['provenance']['checkpoint_sha256']!=MODEL_SHA):
        raise ValueError('frozen run checksum mismatch')
    cut=defaultdict(list); raw_nll=[]; missing_actual=0
    decisive=defaultdict(list); corpus_natural=Counter(); labels=Counter(); candidate_quality=Counter()
    for rid,row in rs.items():
        score=scores[rid]; judge=verdicts[rid]
        causal,b=validate(row)
        keys=('id','game_id','split','ply')
        if any(row[k]!=score[k] or row[k]!=judge[k] for k in keys) or any(row[k]!=score[k] for k in ('fen','actual','side')):
            raise ValueError('row join mismatch')
        if judge['input_fingerprint']!=fp(causal):
            raise ValueError('adjudicated different causal fixture')
        moves={x['move']:x for x in score['alternatives']}
        designated={x['move'] for x in row['alternatives']}
        if set(moves)!=designated or set(judge['alternatives'])!=designated:
            raise ValueError('alternative set differs')
        legal=sorted(x.uci() for x in b.legal_moves)
        if score['legal']!=legal or score['raw_pick'] not in legal or score['weighted_pick'] not in legal:
            raise ValueError('illegal reference selection')
        for field in ('raw_probs','style_weights'):
            mass=score[field]
            if len(mass)!=len(legal) or not all(math.isfinite(x) and 0<=x<=1 for x in mass) or abs(math.fsum(mass)-1)>1.e-6:
                raise ValueError('invalid referenced probability distribution')
        for a,v in moves.items():
            idx=legal.index(a)
            if (v['raw_probability']!=score['raw_probs'][idx] or v['style_weight']!=score['style_weights'][idx] or
                 v['shortlisted']!=(v['style_weight']>0)):
                raise ValueError('candidate distribution alignment differs')
        history=row['actual']; hv=moves[history]; ha=judge['alternatives'][history]
        if hv['raw_probability']<=0:raise ValueError('actual move absent from native distribution')
        raw_nll.append(-math.log(hv['raw_probability']))
        missing_actual+=int(not hv['shortlisted'])
        r={**row,'raw_match':int(score['raw_pick']==history),'style_match':int(score['weighted_pick']==history),
           'actual_shortlisted':hv['shortlisted']}
        cut['all'].append(r)
        cut['primary:'+row['primary_stratum']].append(r)
        for t in row['tags']:cut['tag:'+t].append(r)
        for alt in row['alternatives']:
            u=alt['move']
            av=moves[u]; v=judge['alternatives'][u]
            labels[alt['kind']+':'+v['label']]+=1
            candidate_quality[alt['kind']+':'+v['quality']]+=1
            if alt['kind']!='tempting_offer':continue
            corpus_natural['listed']+=1
            for key,condition in (('native_top8',av['shortlisted']),('native_mass_ge_1pct',av['raw_probability']>=.01)):
                corpus_natural[key]+=int(condition)
            # Strict classes require an identified viable move and worse alternative.
            # Count bounds-driven unsound alternatives without equating their material line with a sacrifice.
            kinds=[]
            if 'declined_risk' in row['tags']:
                kinds.append('declined_temptation_descriptive')
                if ha['quality']=='viable' and v['quality']=='refuted':
                    kinds.append('safe_vs_refuted_temptation')
                    if v['label']=='refuted_material_risk':
                        kinds.append('safe_vs_refuted_sacrifice_strict')
            if ha['label']=='viable_material_risk' and v['quality']=='refuted':
                kinds.append('viable_historical_sacrifice_vs_refuted_offer')
            for k in kinds:
                decisive[k].append((r,(pair(hv['raw_probability'],av['raw_probability']),
                                         pair(hv['style_weight'],av['style_weight']))))
        if ha['label']=='viable_material_risk':
            for alt in row['alternatives']:
                if alt['kind']!='quiet_alternative':continue
                av=moves[alt['move']]
                if judge['alternatives'][alt['move']]['quality']=='refuted':
                    decisive['viable_historical_sacrifice_vs_refuted_quiet'].append((r,(
                       pair(hv['raw_probability'],av['raw_probability']),pair(hv['style_weight'],av['style_weight']))))
    # Keep unsupported categories visible when a frozen rule supplies no usable cases.
    decisive_keys=('declined_temptation_descriptive','safe_vs_refuted_temptation','safe_vs_refuted_sacrifice_strict',
                   'viable_historical_sacrifice_vs_refuted_offer','viable_historical_sacrifice_vs_refuted_quiet')
    return {'scope':next(iter(rs.values()))['split'],'fixtures':len(rs),'games':len({r['game_id'] for r in rs.values()}),
            'hashes':{'fixture':sha(fixture),'reference':sha(ref),'adjudication':sha(oracle)},
            'full_raw_nll':float(np.mean(raw_nll)),'style_actual_outside_shortlist':missing_actual,
            'picks':{k:paired_stats(v,[(r['raw_match'],r['style_match']) for r in v]) for k,v in cut.items()},
            'pairwise_actual_preference':{k:paired_stats([x[0] for x in decisive[k]],[x[1] for x in decisive[k]]) for k in decisive_keys},
            'material_labels_by_kind':labels,'quality_labels_by_kind':candidate_quality,'temptation_coverage':corpus_natural,
            'observed_trajectories':get_historical_trajectories(list(rs.values())),
            'limitations':['Game-bootstrap intervals descriptive for fixed strata; absent or small bins do not support generalization.',
                 'Pairwise ties count as 0.5. Descriptive historical preference is not a soundness claim.',
                 'Styled weights truncate the legal distribution; excluded actual moves are reported without applying a fake probability floor.',
                 'Qualified engine-relative moves are finite-budget labels, not expert analysis or indications of intent.']}

def main():
    q=argparse.ArgumentParser(description=__doc__)
    for k in ('fixture','reference','adjudication','out'):q.add_argument('--'+k,type=Path,required=True)
    a=q.parse_args()
    res=compare(a.fixture,a.reference,a.adjudication)
    with a.out.open('x') as out:json.dump(res,out,indent=2,allow_nan=False);out.write('\n')
    print(res['scope'],res['picks']['all'],res['material_labels_by_kind'],flush=True)
if __name__=='__main__':main()
