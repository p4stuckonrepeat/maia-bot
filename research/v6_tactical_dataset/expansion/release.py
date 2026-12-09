"""Publish only expansion development fixtures with validated provenance and machine evidence."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import chess
import chess.pgn
from tal.protocol import game_id
from research.v6_independent.split_guard import identify, RESULTS
from research.v6_tactical_dataset import adjudicate as oracle
from research.v6_tactical_dataset.extract import describe, trajectory
from research.v6_independent.historical import pressure
from research.v6_independent.tactical import material

KEPT=('kind','quality','label','regret','material_delta_by_horizon','same_reply','stable_defense',
      'stable_material_loss_h4','stable_material_loss_h6','compensation_h4','compensation_h6','censoring')
SHARD=28

def read(path):return [json.loads(l) for l in path.read_text().splitlines()]
def index(rows,key='id'):
    rs={r[key]:r for r in rows}
    if len(rs)!=len(rows):raise ValueError('duplicate fixture IDs')
    return rs

def path_allowed(p):
    if any(w in str(p.resolve()).casefold() for w in ('qualification','reserve','holdout')):
        raise ValueError('protected inputs are never released')

def load_corpus(p):
    m=json.loads((p/'manifest.json').read_text())
    part=m['parts']['development']
    pg=p/part['file']; member=p/part['membership_file']
    if oracle.digest(pg)!=part['sha256'] or oracle.digest(member)!=part['membership_sha256']:
        raise ValueError('corpus hash mismatch')
    membership=index(json.loads(member.read_text())['development'])
    records={}
    with pg.open() as f:
        while g:=chess.pgn.read_game(f):
            v=identify(g)
            if not v or g.errors or g.headers['Result'] not in RESULTS or g.board().fen()!=chess.STARTING_FEN:
                raise ValueError('source is not a legal completed Tal score')
            gid=game_id(v)
            if gid in records:raise ValueError('duplicate completed game')
            records[gid]=(v,g.headers['Result'])
    if len(records)!=part['games'] or set(records)!=set(membership):raise ValueError('game membership mismatch')
    return part['sha256'],membership,records

def aligned(row,check):
    r,b=oracle.validate(row)
    if row['split']!='development' or check['input_fingerprint']!=oracle.fp(r) or any(row[k]!=check[k] for k in ('id','game_id','ply','split')):
        raise ValueError('frozen adjudication does not match causal fixture')
    if set(check['alternatives'])!={x['move'] for x in r['alternatives']}:
        raise ValueError('adjudicated alternatives do not match')

def compact(check):
    return {m:{k:x[k] for k in KEPT} for m,x in check['alternatives'].items()}

def source_sacrifice(path,report_name='sacrifices-report.json'):
    rep=json.loads((path/report_name).read_text())
    xs=list(sorted(path.glob('sacrifices-fixtures-*.jsonl')))
    ys=list(sorted(path.glob('sacrifices-scored-*.jsonl')))
    if [oracle.digest(x) for x in ys]!=rep['score_hashes']:raise ValueError('sacrifice score seal mismatch')
    seal_path=path/'sacrifices-seal.json'
    if oracle.digest(seal_path)!=rep['seal_sha256'] or [oracle.digest(x) for x in xs]!=json.loads(seal_path.read_text())['shards']:
        raise ValueError('sacrifice fixture seal mismatch')
    fixtures=index([r for p in xs for r in read(p)])
    scored=index([r for p in ys for r in read(p)],'case_id')
    if set(fixtures)!=set(scored):raise ValueError('sacrifice fixture/scoring mismatch')
    return fixtures,scored

def rows_out(rows,checks,keep):
    out=[]
    for k,row in rows.items():
        check=checks[k];aligned(row,check)
        actual=check['alternatives'][row['actual']]
        if keep(actual):
            out.append({**row,'referee':compact(check),'human_annotation_status':'not_collected'})
    return out

def main():
    q=argparse.ArgumentParser(description=__doc__)
    for n in ('corpus','motifs','motif-referee','sacrifices','negatives','out','prior-development'):
        q.add_argument('--'+n,type=Path,required=True)
    q.add_argument('--unsound',type=Path)
    q.add_argument('--motif-followup',type=Path)
    q.add_argument('--motif-panel',type=Path)
    q.add_argument('--extra-negatives',type=Path,action='append',default=[])
    a=q.parse_args()
    for x in vars(a).values():
        if isinstance(x,list):
            for p in x:path_allowed(p)
        elif x:path_allowed(x)
    source_sha,membership,archive=load_corpus(a.corpus)
    old={key(r) for p in a.prior_development.glob('development-fixtures-*.jsonl') for r in read(p)}
    if len(old)!=56:raise ValueError('expected parent registered development set')
    mp=a.motifs/'motifs-development.jsonl'; mf=a.motif_referee/'engine-motifs.jsonl'
    m_report=json.loads((a.motif_referee/'report.json').read_text())
    if m_report['source_sha256']!=oracle.digest(mp) or m_report['results_sha256']!=oracle.digest(mf):
        raise ValueError('motif seals mismatch')
    mr=index(read(mp)); mc=index(read(mf))
    if set(mr)!=set(mc):raise ValueError('expected every archived motif adjudicated')
    data={'observed-motifs':rows_out(mr,mc,lambda v:True)}
    panel_roles={}
    if a.motif_followup:
        m2=a.motif_followup/'motifs-development.jsonl'; f2=a.motif_followup/'engine-motifs.jsonl'
        second=json.loads((a.motif_followup/'report.json').read_text())
        if second['source_sha256']!=oracle.digest(m2) or second['results_sha256']!=oracle.digest(f2):
            raise ValueError('supplemental motif seals mismatch')
        w=index(read(m2)); j=index(read(f2))
        if set(w)!=set(j) or set(w)&set(mr) or second['reused_cases']!=len(mr):
            raise ValueError('unexpected supplemental motif membership')
        if not a.motif_panel or oracle.digest(a.motif_panel)!=second['wide_fixture_sha256']:
            raise ValueError('full development motif selection does not match the supplemental seal')
        panel=index(read(a.motif_panel))
        if set(panel)!=(set(w)|set(mr)) or {x['split'] for x in panel.values()}!={'development'}:
            raise ValueError('invalid development motif panel membership')
        panel_roles={i:r['selection_labels'] for i,r in panel.items()}

        # Base shards remain byte-identical. Drop any repeated exact boards from the supplement.
        base_boards={key(r) for r in data['observed-motifs']}
        data['observed-motifs-supplement']=[r for r in rows_out(w,j,lambda v:True) if key(r) not in base_boards]
    sx,sy=source_sacrifice(a.sacrifices)
    data['compensation-h6']=rows_out(sx,{k:v['adjudication'] for k,v in sy.items()},
           lambda v:v['label']=='viable_material_risk' and v['compensation_h6'])
    data['refuted-played-sacrifices']=rows_out(sx,{k:v['adjudication'] for k,v in sy.items()},
           lambda v:v['label']=='refuted_material_risk')
    if a.unsound:
        ux,uy=load_unsound(a.unsound)
        data['refuted-played-sacrifices']+=rows_out(ux,uy,lambda v:v['label']=='refuted_material_risk')
        data['compensation-h6-secondary']=rows_out(ux,uy,
              lambda v:v['label']=='viable_material_risk' and v['compensation_h6'])
    data['credible-refuted-alternatives']=[]
    for directory in [a.negatives,*a.extra_negatives]:
        np=directory/'oracle-fixtures.jsonl'; nc=directory/'oracle/adjudications.jsonl'
        nrep=json.loads((directory/'report.json').read_text())
        if nrep['credible_fixture_boards']:
            rows=index(read(np)); judge=index(read(nc))
            if (nrep['oracle_fixture_sha256']!=oracle.digest(np) or
                nrep['adjudication_sha256']!=oracle.digest(nc) or set(rows)!=set(judge)):
                raise ValueError('hard negative seals mismatch')
            scout_path=directory/'scout.jsonl'
            if nrep['scout_sha256']!=oracle.digest(scout_path):raise ValueError('neural scout seal mismatch')
            scout=index(read(scout_path))
            if set(scout)!=set(rows):raise ValueError('unmatched neural scout')
            findings=json.loads((directory/'confirmed.json').read_text())
            by= {}
            for f in findings:by.setdefault(f['id'],[]).append(f)
            for k,r in rows.items():
                check=judge[k];aligned(r,check)
                keep=by.get(k,[])
                if not keep:continue
                ordered={x['move']:x for x in scout[k]['offers']}
                if any(m['move'] not in ordered or ordered[m['move']]['raw_probability']!=m['raw_probability']
                       or not 1<=ordered[m['move']]['raw_rank']<=8 for m in keep):
                    raise ValueError('reported hard negative no longer matches the frozen shortlist scouting')
                if (not all(check['alternatives'][m['move']]['label']=='refuted_material_risk'
                             and m['raw_probability']>=.01 and m['actual']==r['actual'] for m in keep) or
                    check['alternatives'][r['actual']]['quality']!='viable'):
                    raise ValueError('hard negative does not meet the frozen thresholds')
                data['credible-refuted-alternatives'].append({**r,'referee':compact(check),'hard_negatives':keep,
                                                            'human_annotation_status':'not_collected'})
    a.out.mkdir(parents=True,exist_ok=False)
    report={}; all_ids=set(); all_positions=set(); motif_counts={}
    for tag,group in data.items():
        # Keep distinct positions within categories and audit all historical prefixes.
        positions=set();games=set(); origins=Counter(); outcomes=Counter(); hashes={}; drops=Counter(); kept=[]
        for row in group:
            case,b=oracle.validate(row); gid=row['game_id']; i=row['ply']; pos=key(row)
            v,result=archive[gid]; info=membership[gid]
            if (case['split']!='development' or i<24 or i in info['blocked_plies'] or
                 v['moves'][:i]!=row['history'] or v['moves'][i]!=row['actual'] or (b.turn!=v['tal'])):
                raise ValueError('protected or non-archival fixture in release')
            # Do not publish original v2 test games as development fixtures,
            # even if measured as archival diagnostic evidence.
            if info['origin'] in ('v2_known_unscored_test','v2_published_test_exposed'):
                drops['original_v2_test_role_ineligible_for_release']+=1;continue
            if pos in old: drops['previous_published_board']+=1;continue
            if pos in positions:drops['same_category_exact_board']+=1;continue
            # Add the parent schema without modifying the frozen list of UCI/kind pairs.
            first_blocked=min((p for p in info['blocked_plies'] if p>i),default=len(v['moves'])+1)
            if first_blocked==i+1:
                drops['protected_immediate_followthrough']+=1;continue
            move_objs=[chess.Move.from_uci(u) for u in v['moves'][i:min(i+16,first_blocked-1)]]
            p0=pressure(b,b.turn);own0=pressure(b,not b.turn);m0=material(b,b.turn)
            observed=trajectory(b,move_objs,p0,m0,own0)
            alts=[{**a,**describe(b,chess.Move.from_uci(a['move']),b.turn,p0,m0,own0)} for a in row['alternatives']]
            row={**row,'source_observed':row.get('observed'),'observed':observed,'alternatives':alts,
                 'primary_stratum':row.get('primary_stratum') or row.get('primary') or row.get('selection_labels',[tag])[0],
                 'tags':row.get('tags',[tag])}
            row={**row,'archival_development':{'source_result':result,'tal_outcome':info['outcome'],
                  'known_v2_exposure':info['origin'],'year':info['year'],'event':info['event'],
                  'site_year':info['siteyear']}}
            if gid in membership and row['id'] in panel_roles and tag.startswith('observed-motifs'):
                row['selection_labels']=panel_roles[row['id']]
                for k in row['selection_labels']:
                    rec=motif_counts.setdefault(k,Counter());rec['published']+=1
                    rec['viable']+=int(row['referee'][row['actual']]['quality']=='viable')
                    rec['from_losses']+=int(info['outcome']=='loss')
            kept.append(row);positions.add(pos);all_positions.add(pos);all_ids.add(row['id'])
            games.add(gid);origins[info['origin']]+=1;outcomes[info['outcome']]+=1
        for i in range(0,len(kept),SHARD):
            p=a.out/f'{tag}-{i//SHARD+1:02d}.jsonl.gz'
            p.write_bytes(gzip.compress(b''.join(oracle.payload(r)+b'\n' for r in kept[i:i+SHARD]),mtime=0))
            hashes[p.name]=oracle.digest(p)
        report[tag]={'rows':len(kept),'games':len(games),'outcomes':outcomes,'exposure':origins,'case_exclusions':drops,
                     'shard_sha256':hashes}
    (a.out/'manifest.json').write_text(json.dumps({'source_sha256':source_sha,'distinct_released_ids':len(all_ids),
       'distinct_released_boards':len(all_positions),'categories':report,'published_motif_counts':motif_counts,'human_annotations':0,'role':'development'},
       indent=2,allow_nan=False)+'\n')

def key(r):return ' '.join(r['fen'].split()[:4])

def load_unsound(d):
    # Identical on-disk contract to the sacrifice expansion runner.
    a,b=source_sacrifice(d,'unsound-actual-report.json')
    return a,{k:v['adjudication'] for k,v in b.items()}

if __name__=='__main__':main()
