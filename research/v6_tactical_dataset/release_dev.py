"""Publish development fixture shards and compact machine annotations; never export qualification."""
import argparse
from collections import Counter
import json
from pathlib import Path
from research.v6_tactical_dataset.adjudicate import validate,fp
from research.v6_tactical_dataset.metrics import read,sha

def parse_fixture(path):
    if any(w in str(path.resolve()).lower() for w in ('qualification','holdout','reserve')):
        raise ValueError('protected role may not be exported')
    rows=read(path)
    if {r['split'] for r in rows.values()}!={'development'}:
        raise ValueError('only development fixtures may be exported')
    return rows

def write_rows(path,rows):
    with path.open('x') as out:
        for r in rows:out.write(json.dumps(r,separators=(',',':'),ensure_ascii=False,allow_nan=False)+'\n')

def verify_adjudication(source,fixture,rows):
    summary=json.loads((source.parent/'report.json').read_text())
    if summary['fixture_sha256']!=sha(fixture) or summary['adjudication_sha256']!=sha(source):
        raise ValueError('adjudication seal mismatch')
    labels=read(source)
    if set(labels)!=set(rows) or any(row['input_fingerprint']!=fp(validate(rows[k])[0]) for k,row in labels.items()):
        raise ValueError('adjudicated different causal fixture')
    return labels

def keymove(a):
    keep=('kind','label','quality','regret','material_delta_by_horizon','same_reply','stable_defense',
          'stable_material_loss_h4','stable_material_loss_h6','compensation_h4','compensation_h6','censoring')
    return {k:a[k] for k in keep}

def main():
    q=argparse.ArgumentParser(description=__doc__)
    for n in ('fixtures','reference','adjudication','deeper','hard','hard-adjudication','out'):
        q.add_argument('--'+n,type=Path,required=True)
    a=q.parse_args()
    base=parse_fixture(a.fixtures); hard=parse_fixture(a.hard)
    ref=read(a.reference)
    seal=json.loads(a.reference.with_suffix('.manifest.json').read_text())
    if set(base)!=set(ref) or seal['fixture_sha256']!=sha(a.fixtures) or seal['reference_sha256']!=sha(a.reference):
        raise ValueError('reference seal mismatch')
    labels=verify_adjudication(a.adjudication,a.fixtures,base)
    extra=verify_adjudication(a.deeper,a.fixtures,base)
    hl=verify_adjudication(a.hard_adjudication,a.hard,hard)
    a.out.mkdir(parents=True,exist_ok=False)
    # Copy exact bytes and preserve line order for SHA reproducibility.
    lines=a.fixtures.read_bytes().splitlines(keepends=True)
    for i in range(0,len(lines),16):
        (a.out/f'development-fixtures-{i//16+1:02d}.jsonl').write_bytes(b''.join(lines[i:i+16]))
    write_rows(a.out/'development-machine-annotations.jsonl',(
      {'id':k,'human_review':'not_collected','scheme':'finite_stockfish_17_1_3000_15000_nodes',
       'actual':r['actual'],'alternatives':{m:keymove(v) for m,v in labels[k]['alternatives'].items()},
       'reference':{f:ref[k][f] for f in ('raw_pick','weighted_pick','shortlist','alternatives')}}
       for k,r in base.items()))
    trans=Counter()
    for k in base:
        for m,v in labels[k]['alternatives'].items():
            trans[v['label']+' -> '+extra[k]['alternatives'][m]['label']]+=1
    deeper_annotations=[{'id':k,'human_review':'not_collected','scheme':'finite_stockfish_17_1_12000_60000_nodes',
                          'alternatives':{m:keymove(v) for m,v in extra[k]['alternatives'].items()}} for k in base]
    write_rows(a.out/'development-deeper-annotations.jsonl',deeper_annotations)
    hrows=[]; diag=Counter()
    for k,r in hard.items():
        anchor=r['scout_base_case']
        if anchor not in base:raise ValueError('challenge case not from checked development input')
        hx=hl[k]['alternatives']
        actual=r['actual']; alt=r['alternatives'][1]['move']; hm=hx[actual]; ha=hx[alt]
        diag['cases']+=1
        diag['hard_refuted']+=int(ha['quality']=='refuted')
        diag['historical_viable_and_hard_refuted']+=int(hm['quality']=='viable' and ha['quality']=='refuted')
        diag['historical_viable_and_hard_refuted_material_risk']+=int(hm['quality']=='viable' and ha['label']=='refuted_material_risk')
        hrows.append({'id':k,'scout_base_case':anchor,'actual':actual,'counterfactual':alt,
                      'scout_probability':r['scout_raw_probability'],'human_review':'not_collected',
                      'alternatives':{m:keymove(v) for m,v in hx.items()}})
    write_rows(a.out/'development-hard-negatives.jsonl',hrows)
    summary={'development_fixture_sha256':sha(a.fixtures),'deep_label_transitions':trans,
             'hard_diagnostic':diag,'development_games':len({v['game_id'] for v in base.values()}),
             'registered_adjudication_sha256':sha(a.adjudication),'deeper_adjudication_sha256':sha(a.deeper),
             'hard_adjudication_sha256':sha(a.hard_adjudication),
             'files':{x.name:sha(x) for x in sorted(a.out.iterdir())}}
    (a.out/'release-manifest.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n')
    print(summary,flush=True)
if __name__=='__main__':main()
