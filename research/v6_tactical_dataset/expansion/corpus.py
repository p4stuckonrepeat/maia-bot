"""One-way development archive with private quarantine and source-exposure flags."""
from __future__ import annotations
import argparse,collections,hashlib,io,json,math,tempfile
from pathlib import Path
import chess
import chess.pgn
from tal.protocol import game_id
from research.v6_independent.split_guard import ARCHIVE,SPLIT,classifier_inputs,digest,games,identify
from research.v6_tactical_dataset import corpus as original

BASE_MANIFEST_SHA='110a42764f29f476bab2f7156e7aa7326d04f1889af9aa4e0ae3b6b7929d030b'
WEIGHTS={'win':1.,'draw':1.,'loss':2.}
SALT=b'v6-tactics-expansion-qualification-board-v1:'

def render(rows,out):
    for r in rows:
        g=chess.pgn.Game(headers={k:v for k,v in r['headers'].items() if k in original.SAFE_HEADERS})
        n=g
        for u in r['moves']:n=n.add_variation(chess.Move.from_uci(u))
        print(g.accept(chess.pgn.StringExporter(headers=True,variations=False,comments=False)),file=out,end='\n\n')

def frozen_quarantine(archive,phase5,evidence,frozen):
    """Reuse exact sealed selection; intercept PGN writing, compare digest only.
    Old qualification/evaluator PGNs or outputs are never opened by this code.
    """
    if digest(frozen)!=BASE_MANIFEST_SHA:raise ValueError('frozen qualification manifest changed')
    expected=json.loads(frozen.read_text())
    memo={};captured={}
    writer,hashfile=original.write_pgn,original.digest
    def capture(rows,path):
        data=io.StringIO()
        render(rows,data)
        sha=hashlib.sha256(data.getvalue().encode('utf-8')).hexdigest()
        name=path.stem
        if expected['parts'][name]['sha256']!=sha or expected['parts'][name]['games']!=len(rows):
            raise ValueError('reconstructed cohort does not authenticate')
        memo[path]=sha
        captured[name]=tuple(rows)
    def hash_override(path):
        return memo[path] if path in memo else hashfile(path)
    try:
        original.write_pgn=capture
        original.digest=hash_override
        with tempfile.TemporaryDirectory(prefix='v6-tactics-membership-') as td:
            out=Path(td)/'digest-only'
            original.run(archive,phase5,evidence,out,expected['requested_games_per_role'])
            actual=json.loads((out/'manifest.json').read_text())
            if actual!=expected:raise ValueError('cohort reconstruction provenance mismatch')
    finally:
        original.write_pgn=writer
        original.digest=hashfile
    return captured

def board_hash(b):
    # Starting position and clocks are not novelty. Legal EP rights, castling,
    # side-to-move and placement are retained; transpositions in move-order link.
    key=' '.join(b.fen(en_passant='legal').split()[:4])
    return hashlib.sha256(SALT+key.encode()).digest()

def board_ids(seq):
    b=chess.Board()
    yield board_hash(b)
    for u in seq:
        b.push_uci(u)
        yield board_hash(b)

def blocked_plies(seq,hashes):
    return [i for i,x in enumerate(board_ids(seq)) if i<len(seq) and x in hashes]

def weighted_priority(gid,res):
    code=hashlib.sha256(('v6-expansion-first-pass-v1:'+gid).encode()).hexdigest()
    u=(int(code[:13],16)+1)/((1<<52)+1)
    return -math.log(u)/WEIGHTS[res]

def require_inputs(paths):
    if any('reserve' in str(p.resolve()).casefold() for p in paths):raise ValueError('reserve paths forbidden')
def run(archive,phase5,evidence,frozen,out):
    train_path=phase5/'train.pgn'
    require_inputs((archive,train_path,evidence,frozen,out))
    if digest(train_path)!=original.PHASE5_TRAIN:raise ValueError('unpinned Phase5 development source')
    sealed=frozen_quarantine(archive,phase5,evidence,frozen)
    qual=sealed['evaluation'];olddev=sealed['development']
    q_ids={r['id'] for r in qual}; q_sites={r['siteyear'] for r in qual}
    q_long={r['moves'][:24] for r in qual}
    q_boards={x for r in qual for x in board_ids(r['moves'])}
    d_ids={r['id'] for r in olddev}
    del sealed,qual,olddev
    independent,_=original.read_known(evidence)
    train,dev,test,prior=classifier_inputs(archive)
    groups={k:{game_id(v) for v in rows} for k,rows in [('v2_supervised_train',train),('v2_development_exposed',dev),
                                                         ('v2_known_test',test),('v2_published_test_exposed',prior)]}
    train_open={tuple(g['moves'][:12]) for g in train if len(g['moves'])>=12}
    kept=[]; cuts=collections.Counter(); covered=collections.Counter(); seen=set()
    with train_path.open(encoding='utf-8') as f:
        for g in games(f):
            v=identify(g)
            if v is None or not original.legal(g):cuts['not_completed_legal_standard']+=1;continue
            gid=game_id(v); seq=tuple(v['moves']); yr=original.month_year(g)
            if not yr or not original.norm(g.headers['Site']) or not original.norm(g.headers['Event']):
                cuts['metadata_unknown']+=1;continue
            if len(seq)<40:cuts['under_40_plies']+=1;continue
            if gid in q_ids:cuts['qualification_exact_game']+=1;continue
            if gid in d_ids:cuts['registered_v6_development_game']+=1;continue
            if gid in independent:cuts['prior_independent_v6_fixture']+=1;continue
            loc=original.siteyear(g,yr)
            if loc in q_sites: cuts['qualification_site_year']+=1;continue
            if seq[:24] in q_long:cuts['qualification_24ply_prefix']+=1;continue
            if gid in seen:raise ValueError('duplicate verified Phase5 train source')
            seen.add(gid)
            flags={k:gid in ids for k,ids in groups.items()}
            if sum(flags[k] for k in ('v2_supervised_train','v2_development_exposed','v2_known_test'))!=1:
                origin='unverified_v2_membership'
            elif flags['v2_published_test_exposed']:origin='v2_published_test_exposed'
            elif flags['v2_known_test']:origin='v2_known_unscored_test'
            else:origin=next(k for k in ('v2_supervised_train','v2_development_exposed') if flags[k])
            result=original.result(g,v['tal'])
            blocked=blocked_plies(seq,q_boards)
            # Counts include only the player's actual decision turns.
            own=sum((i%2==0)==v['tal'] for i in range(len(seq)))
            quarantined=sum((i%2==0)==v['tal'] for i in blocked)
            own_late=sum((i%2==0)==v['tal'] for i in range(30,len(seq)))
            quarantined_late=sum((i%2==0)==v['tal'] and i>=30 for i in blocked)
            if own_late==quarantined_late:cuts['no_safe_late_decision']+=1;continue
            covered['tal_turns']+=own;covered['tal_turns_blocked']+=quarantined
            covered['late_tal_turns']+=own_late;covered['late_tal_turns_blocked']+=quarantined_late
            kept.append(dict(id=gid,moves=seq,headers=dict(g.headers),year=yr,era=yr//10,outcome=result,
                             color='white' if v['tal'] else 'black',event=original.event(g,yr),siteyear=loc,origin=origin,
                             v2_flags=flags,shares_12ply_v2_train=seq[:12] in train_open,
                             blocked_plies=blocked,sampling_weight=WEIGHTS[result],sampling_priority=weighted_priority(gid,result)))
    kept.sort(key=lambda r:(r['sampling_priority'],r['id']))
    if not kept:raise ValueError('empty safe corpus')
    assert all(r['id'] not in (q_ids|d_ids|independent) and r['siteyear'] not in q_sites and r['moves'][:24] not in q_long for r in kept)
    out.mkdir(exist_ok=False,parents=True)
    pgn=out/'development.pgn'
    with pgn.open('x',encoding='utf-8') as f:render(kept,f)
    index=out/'development-membership.json'
    index.write_text(json.dumps({'development':[{k:v for k,v in r.items() if k not in ('moves','headers')} for r in kept]},
                                indent=2,ensure_ascii=False)+'\n')
    by=collections.Counter(r['outcome'] for r in kept)
    first100=collections.Counter(r['outcome'] for r in kept[:100])
    m={'purpose':'v6 tactical expansion DEVELOPMENT ONLY','archive_url':'https://www.pgnmentor.com/players/Tal.zip',
       'archive_sha256':ARCHIVE,'phase5_source_role':'train','phase5_source_sha256':original.PHASE5_TRAIN,
       'v2_split_fingerprint':SPLIT,'original_corpus_manifest_sha256':BASE_MANIFEST_SHA,
       'exclusions_by_first_reason':cuts,'board_quarantine_counts':covered,'sampling_weights':WEIGHTS,
       'first_100_weighted_order_outcomes':first100,
       'parts':{'development':{'file':pgn.name,'sha256':digest(pgn),'games':len(kept),
         'membership_file':index.name,'membership_sha256':digest(index),
         'event_groups':len({r['event'] for r in kept}),'site_year_groups':len({r['siteyear'] for r in kept}),
         'year_range':[min(r['year'] for r in kept),max(r['year'] for r in kept)],'outcomes':by,
         'by_original_v2_exposure':collections.Counter(r['origin'] for r in kept),
         'era_by_decade':collections.Counter(r['era'] for r in kept)}},
       'contract':'Private membership sidecar is mandatory. Skip zero-based blocked_plies before any feature readout or target generation. PGN contains full legal archival scores to preserve causal history, not every position is an admissible tactical anchor. Graylisted boards are exact current position hashes from the previously frozen qualification set (first four FEN fields, legal en-passant); never open that PGN or its prior evaluator outputs. Old development excluded game-wide. No later reserve used.',
       'limits':['All rows are development only regardless of original v2 membership. Known unscored test means absent from v2 supervised train/dev/59-game published subset; upstream pretraining broad exposure and earlier unrelated evaluation not certified.',
                 'Preserve mixed outcome coverage by retaining all eligible games; fixed priority upweights Tal losses only when using a bounded prefix. Outcomes never enter policy features.',
                 'Transient membership reconstruction verifies a frozen PGN digest in memory; no prior qualification PGN, positions, individual game IDs or tactical labels are emitted.',
                 'Exact board quarantine is anchor-specific; move-prefix preservation is necessary for causal history. Never use a blocked anchor or pool with the final qualification.']}
    (out/'manifest.json').write_text(json.dumps(m,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps({k:m[k] for k in ('parts','exclusions_by_first_reason','board_quarantine_counts','first_100_weighted_order_outcomes')},indent=2))
def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ('archive','phase5','evidence','frozen','out'):a.add_argument('--'+n,required=True,type=Path)
    q=a.parse_args();run(q.archive,q.phase5,q.evidence,q.frozen,q.out)
if __name__=='__main__':main()
