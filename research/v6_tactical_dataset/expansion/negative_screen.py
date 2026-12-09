"""Larger soft-gated scout with strict original single-board rechecks."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import argparse
import json
import torch

from research.v6_tactical_dataset.expansion.negatives import (
    BOOK_SHA, adjudicate, blind, board, classify, digest, guarded, lines, role_input, scans, sealed,
)


def jj(path,data):
    with path.open('x') as out:
        for r in data: out.write(json.dumps(r,separators=(',',':'),allow_nan=False)+'\n')


def packed(policy, rows, batch):
    from maia3.dataset import tokenize_board, get_historical_tokens, get_legal_moves_mask
    from maia3.utils import mirror_move
    cfg=policy.cfg
    with torch.inference_mode():
        for start in range(0,len(rows),batch):
            bb=[board(r) for r in rows[start:start+batch]]
            encoded=[]
            for b in bb:
                c=b.copy(stack=True); hist=[tokenize_board(c)]
                while len(hist)<cfg.history and c.move_stack:
                    c.pop(); hist.append(tokenize_board(c))
                encoded.append(get_historical_tokens(hist[::-1],cfg,0.,0.,0.,0.))
            t=torch.stack(encoded)
            z,*_=policy.net(t,torch.full((len(t),),2800),torch.full((len(t),),2600))
            for i,b in enumerate(bb):
                mask=get_legal_moves_mask(b,policy.indices)
                ids={policy.indices[u if b.turn else mirror_move(u)]:u for u in sorted(m.uci() for m in b.legal_moves)}
                if set(ids)!=set(torch.where(mask)[0].tolist()): raise ValueError('batched legal support mismatch')
                prob=z[i].float().masked_fill(~mask,float('-inf')).softmax(-1)
                top=[ids[j] for j in torch.topk(prob,min(12,len(ids))).indices.tolist()]
                yield rows[start+i],b,{u:float(prob[j]) for j,u in ids.items()},top
            if (start//batch)%4==0:
                print('wide batch',min(start+batch,len(rows)),len(rows),flush=True)


def prospective(r,raw,top):
    return any(q['move'] in top and raw[q['move']]>=.008 for q in r['qualifying_moves'])


def exact_offers(r,raw,top):
    return sorted([dict(q,raw_probability=raw[q['move']],raw_rank=top.index(q['move'])+1)
                  for q in r['qualifying_moves'] if q['move'] in top and raw[q['move']]>=.01],
                  key=lambda q:(-q['raw_probability'],q['move']))[:2]


def referee(data,a,seal):
    out=[]
    sectors=2 if len(data)>=70 else 1
    step=(len(data)+sectors-1)//sectors
    args=[]
    for i in range(sectors):
        f=a.out/f'oracle-part{i}.jsonl'
        jj(f,data[i*step:(i+1)*step])
        args.append(SimpleNamespace(stockfish=a.stockfish,fixtures=f,out=a.out/f'oracle{i}',
               fixture_sha256=digest(f),lo_nodes=12000,hi_nodes=60000,max_fixtures=a.cap))
    if digest(a.out/'oracle-fixtures.jsonl')!=seal['oracle_fixture_sha256']:
        raise ValueError('frozen referee fixture mutated')
    with ThreadPoolExecutor(max_workers=sectors) as pool:
        list(pool.map(adjudicate.run,args))
    for arg in args:
        report=json.loads((arg.out/'report.json').read_text())
        location=arg.out/'adjudications.jsonl'
        if digest(location)!=report['adjudication_sha256']:
            raise ValueError('adjudication output hash mismatch')
        out.extend(lines(location))
    jj(a.out/'adjudications.jsonl',out)
    combine_oracle(a.out,seal)
    return out


def combine_oracle(out,seal):
    import shutil
    aggregate=out/'oracle'
    aggregate.mkdir(exist_ok=True)
    file=aggregate/'adjudications.jsonl'
    source=out/'adjudications.jsonl'
    if file.exists():
        if digest(file)!=digest(source): raise ValueError('incompatible existing aggregate')
    else:
        tmp=aggregate/'adjudications.jsonl.tmp'
        shutil.copyfile(source,tmp)
        tmp.replace(file)
    shards={k.parent.name:digest(k) for k in sorted(out.glob('oracle[0-9]/report.json'))}
    sealed(aggregate/'report.json',dict(fixture_sha256=seal['oracle_fixture_sha256'],
              adjudication_sha256=digest(file),verified_shard_reports=shards))


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('corpus','out','checkpoint','stockfish','prior'): p.add_argument('--'+n,type=Path,required=True)
    p.add_argument('--prior-wide',type=Path)
    p.add_argument('--cap',type=int,default=3800)
    p.add_argument('--batch',type=int,default=24)
    p.add_argument('--threads',type=int,default=4)
    a=p.parse_args(argv)
    if not 100<=a.cap<=4500 or not 1<=a.batch<=32 or not 1<=a.threads<=4: p.error('invalid finite budget')
    from research.v6_independent import model
    bp=model.REPO/'book-tal.json'
    if digest(bp)!=BOOK_SHA: raise ValueError('opening book pin mismatch')
    prior=json.loads((guarded(a.prior)/'scout.manifest.json').read_text())
    if (prior['model_sha256']!=model.SHA or prior['neural_checked_boards']!=480
        or digest(a.prior/'scout.jsonl')!=prior['scout_sha256']):
        raise ValueError('prior scout verification failed')
    prior_wide=None
    excluded=480
    if a.prior_wide:
        w=guarded(a.prior_wide)
        prior_wide=json.loads((w/'scout.manifest.json').read_text())
        if (prior_wide['prior_original_scout_sha256']!=prior['scout_sha256'] or prior_wide['earlier_sample_excluded']!=480
            or prior_wide['batched_new_boards']!=3800 or prior_wide['model_sha256']!=model.SHA
            or digest(w/'scout.jsonl')!=prior_wide['scout_sha256']):
            raise ValueError('prior wide discovery seal failed')
        excluded+=prior_wide['batched_new_boards']
    a.out.mkdir(parents=True,exist_ok=False)
    candidates,stats=scans(a.corpus,a.cap+excluded,json.loads(bp.read_text()),rotations=16 if prior_wide else 8)
    old={r['id'] for r in candidates[:480]}
    previous_hits={r['id'] for r in lines(a.prior/'scout.jsonl')}
    if not previous_hits.issubset(old) or len(old)!=480 or any(r['id'] in old for r in candidates[480:]):
        raise ValueError('earlier scout exclusion not reproduced')
    if prior_wide:
        earlier_wide={r['id'] for r in candidates[480:excluded]}
        stated_wide={r['id'] for r in lines(a.prior_wide/'scout.jsonl')}
        if len(earlier_wide)!=3800 or earlier_wide & old or not stated_wide.issubset(earlier_wide):
            raise ValueError('earlier expanded scout exclusion failed')
        old |= earlier_wide
    candidates=candidates[excluded:]
    if old & {r['id'] for r in candidates}: raise ValueError('selected rows overlap earlier searches')
    _,membership,_=role_input(a.corpus)
    def outcomes(rows): return dict(Counter(membership[r['game_id']]['outcome'] for r in rows))
    print('archival geometry pool',len(candidates),outcomes(candidates),dict(stats),flush=True)
    policy=model.load(a.checkpoint,threads=a.threads,mode='review',style=True,book=False)
    scout=[]; oracle_input=[]; counters=Counter(); max_delta=0.
    for i,(r,b,raw,top) in enumerate(packed(policy,candidates,a.batch)):
        tentative=prospective(r,raw,top)
        sample=i%64==0
        if tentative or sample:
            reference,exact_top=policy._score(b)
            counters['single_board_total']+=1
            if sample:
                counters['uniformly_spaced_screen_audits']+=1
                max_delta=max(max_delta,max(abs(reference[k]-raw[k]) for k in reference))
            ranked=exact_offers(r,reference,exact_top)
            if sample and ranked and not tentative:
                counters['audit_false_negative_boards']+=1
            if tentative:
                counters['widened_prospective_boards']+=1
                if ranked:
                    scout.append({k:v for k,v in r.items() if k!='qualifying_moves'}|{'offers':ranked})
                    oracle_input.append(blind(r,ranked))
                else: counters['rejected_by_exact_recheck']+=1
    jj(a.out/'scout.jsonl',scout);jj(a.out/'oracle-fixtures.jsonl',oracle_input)
    seal={'scouting_counts':dict(stats),'batched_new_boards':len(candidates),
          'batched_new_by_outcome':outcomes(candidates),'earlier_sample_excluded':len(old),
          'prior_original_scout_sha256':prior['scout_sha256'],
          **({'prior_wide_scout_sha256':prior_wide['scout_sha256']} if prior_wide else {}),
          'recheck_counts':dict(counters),
          'largest_sample_probability_diff':max_delta,'credible_fixture_boards':len(scout),
          'credible_fixture_by_outcome':outcomes(scout),'credible_offers':sum(len(r['offers']) for r in scout),
          'model_sha256':model.SHA,'oracle_fixture_sha256':digest(a.out/'oracle-fixtures.jsonl'),
          'scout_sha256':digest(a.out/'scout.jsonl'),
          'scope':'Development discovery; batch approximate screening may miss true candidates; every retained offer exactly verified on original single-board logits.'}
    sealed(a.out/'scout.manifest.json',seal)
    print('sealed',seal,flush=True)
    report=seal.copy()
    if scout:
        oracle=referee(oracle_input,a,seal)
        if digest(a.out/'scout.jsonl')!=seal['scout_sha256']: raise ValueError('scout input changed')
        report['result'],findings=classify(scout,oracle)
        sealed(a.out/'confirmed.json',findings)
        report['confirmed_by_outcome']=outcomes(findings)
        report['confirmed_by_exposure']=dict(Counter(r['prior_v2_exposure'] for r in findings))
        report['adjudication_sha256']=digest(a.out/'adjudications.jsonl')
    sealed(a.out/'report.json',report)
    print('report',report,flush=True)

if __name__=='__main__': main()
