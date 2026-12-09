"""Frozen archival decision and standalone behavior benchmark; no platform detector."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import random
import time

import chess
import chess.pgn
import numpy as np

from research.v10.fit_style import archive
from tal.protocol import game_id
from research.v6_independent.historical import motif


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fixtures(path):
    (_,_,games),skipped,digest=archive(path)
    groups=defaultdict(list)
    for g in games:
        prefix=' '.join(g['moves'][:24])
        role='screen' if int(hashlib.sha256(('tal10-behavior-role:'+prefix).encode()).hexdigest()[:8],16)%2 else 'qualification'
        if len(g['moves'])<48:
            continue
        groups[role].append((hashlib.sha256(('tal10-behavior-order:'+game_id(g)).encode()).hexdigest(),prefix,g))
    result=[]
    for role,choices in groups.items():
        seen=set(); selected=[]
        # Five games per color, no duplicated 24-ply opening group per role.
        for side in chess.COLORS:
            n=0
            for _,prefix,g in sorted(choices):
                if g['tal']!=side or prefix in seen:
                    continue
                board=chess.Board();own=[]
                for ply,uci in enumerate(g['moves']):
                    if ply>=30 and board.turn==side and not board.is_game_over(claim_draw=True):
                        own.append((board.copy(stack=True),uci,ply))
                    board.push_uci(uci)
                if len(own)<6:
                    continue
                # Fixed buffered contiguous six-own-turn segment, no model/motif selection.
                start=int(game_id(g)[-8:],16)%(len(own)-5)
                selected.extend({'role':role,'game':game_id(g),'prefix_group':prefix,'year':g['year'],
                                 'result':g['result'],'side':side,'ply':ply,'history':[m.uci() for m in b.move_stack],
                                 'fen':b.fen(),'actual':u} for b,u,ply in own[start:start+6])
                seen.add(prefix);n+=1
                if n==5:break
            if n!=5:raise ValueError('insufficient balanced archival games')
        result.extend(selected)
    assert len(result)==120
    assert not {r['prefix_group'] for r in result if r['role']=='screen'} & {r['prefix_group'] for r in result if r['role']=='qualification'}
    return sorted(result,key=lambda r:(r['role'],r['game'],r['ply'])),digest,skipped


def winner(p):
    return min(p,key=lambda u:(-p[u],u))


def summarize(rows,field):
    out={}
    for role in ('screen','qualification','all'):
        rr=[r for r in rows if role=='all' or r['role']==role]
        groups=sorted({r['game'] for r in rr})
        pergame=[[sum(r[field]==r['actual'] for r in rr if r['game']==g),sum(r['game']==g for r in rr)] for g in groups]
        a=np.array(pergame);rng=np.random.default_rng(101002)
        samples=a[rng.integers(len(a),size=(3000,len(a)))].sum(1)
        sequence={}
        for k in (3,5):
            eligible=[]
            for g in groups:
                gr=sorted([r for r in rr if r['game']==g],key=lambda r:r['ply'])
                for i in range(len(gr)-k+1):
                    segment=gr[i:i+k]
                    if all(segment[j]['ply']==segment[0]['ply']+2*j for j in range(k)):
                        eligible.append(all(r[field]==r['actual'] for r in segment))
            sequence[str(k)]={'sequences':len(eligible),'exact_sequences':sum(eligible),'rate':sum(eligible)/len(eligible) if eligible else None}
        out[role]={'positions':len(rr),'games':len(groups),'exact':sum(r[field]==r['actual'] for r in rr),
                   'match_rate':sum(r[field]==r['actual'] for r in rr)/len(rr),
                   'game_bootstrap95':np.quantile(samples[:,0]/samples[:,1],[.025,.975]).tolist(),
                   'sequences':sequence,
                   'motif_rates':{m:sum(r[field+'_motifs'][m] for r in rr)/len(rr) for m in rr[0][field+'_motifs']}}
    return out


def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--archive',type=Path,required=True);a.add_argument('--checkpoint',type=Path,required=True)
    a.add_argument('--output',type=Path,required=True);a.add_argument('--phase',choices=['historical','arena'],default='historical')
    args=a.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    from research.v6_independent.foundation_loader import load
    from tal.v10_policy import TalSearch, Tal10
    from tal.v10_style import HistoricalStyle
    ref=load(args.checkpoint,'dsc-150m',threads=2)
    if args.phase=='arena':
        arena(args.output,ref);return
    selected,archive_sha,skipped=fixtures(args.archive)
    manifest={'protocol':'tal10-behavior-v1','archival_partition':'original game-hash test; historically reused, not certified untouched',
              'archive_sha256':archive_sha,'checkpoint_sha256':sha(args.checkpoint),
              'policy_sha256':sha(Path('tal/v10_policy.py')),'mode':'rapid','positions':len(selected),
              'games':len({r['game'] for r in selected}),'skipped_archive':skipped,
              'selection':'10 games per role; five per color; six consecutive own turns after ply 30; disjoint first-24-ply groups',
              'fixtures':selected}
    (args.output/'manifest.json').write_text(json.dumps(manifest,separators=(',',':'))+'\n')
    policy=TalSearch(ref,HistoricalStyle(),'rapid')
    rows=[];start=time.monotonic()
    with (args.output/'decisions.jsonl').open('w') as stream:
        for i,r in enumerate(selected):
            b=chess.Board()
            for u in r['history']:b.push_uci(u)
            q=policy.weights(b)
            p=policy.last_root_distribution or q
            chosen=winner(q);raw=winner(p)
            actual=chess.Move.from_uci(r['actual'])
            row={**r,'current':chosen,'native':raw,'actual_motifs':motif(b,actual,b.turn),
                 'current_motifs':motif(b,chess.Move.from_uci(chosen),b.turn),
                 'native_motifs':motif(b,chess.Move.from_uci(raw),b.turn),
                 'current_nll':-math.log(max(q[r['actual']],1e-12)),
                 'native_nll':-math.log(max(p[r['actual']],1e-12)),
                 'stats':policy.last_stats,'root_probabilities':p,'scores':policy.last_continuation_scores}
            # Screen counterfactuals reuse the same sampled continuation evidence.
            # Any selected neural candidate must subsequently be rerun end-to-end.
            for c in (.5,1.0):
                scores=row['scores'];z={u:p[u]*math.exp(c*(s-.5)) for u,s in (scores or {}).items()}
                mass=sum(p[u] for u in z);norm=sum(z.values())
                qc={u:mass*z[u]/norm if u in z else v for u,v in p.items()} if z else p
                label='c'+str(c)
                row[label]=winner(qc);row[label+'_motifs']=motif(b,chess.Move.from_uci(row[label]),b.turn)
            stream.write(json.dumps(row)+'\n');stream.flush();rows.append(row)
            if (i+1)%6==0:
                print(json.dumps({'done':i+1,'total':len(selected),'elapsed_s':round(time.monotonic()-start),
                                  'exact_current':sum(x['current']==x['actual'] for x in rows),
                                  'exact_native':sum(x['native']==x['actual'] for x in rows),
                                  'overrides':sum(x['current']!=x['native'] for x in rows)}),flush=True)
    report={'manifest_sha256':sha(args.output/'manifest.json'),'current':summarize(rows,'current'),
            'native':summarize(rows,'native'),'actual':summarize(rows,'actual'),
            'counterfactual_screen':{c:summarize(rows,c)['screen'] for c in ('c0.5','c1.0')},
            'overrides':{'changed':sum(r['current']!=r['native'] for r in rows),
                         'helped_exact':sum(r['current']==r['actual'] and r['native']!=r['actual'] for r in rows),
                         'hurt_exact':sum(r['native']==r['actual'] and r['current']!=r['actual'] for r in rows)},
            'nll':{name:sum(r[name+'_nll'] for r in rows)/len(rows) for name in ('current','native')},
            'limits':['Teacher-forced archival contexts, not full autonomous Tal game reproduction.',
                      'Historical move matching and motif proxies are not a human/not-human classifier.',
                      'Original test has prior research exposure; upstream model training overlap is unknown.',
                      'Wallclock search budgets can vary by machine load. No platform detection test or human Elo estimate.']}
    (args.output/'report.json').write_text(json.dumps(report,indent=2)+'\n')


def arena(output,ref):
    from research.v6_independent.arena import OPENINGS
    from tal.v10_policy import Tal10
    from chessds_dsc.predictor import PositionInput
    from research.v6_independent.long_horizon import legal_distribution
    policy=Tal10(ref);records=[]
    pgn_path=output/'games.pgn';trace_path=output/'arena-decisions.jsonl'
    # Three opening families, both colors, Blitz budgets and a fixed ply cap.
    # These are replayable standalone diagnostics, not Elo.
    with pgn_path.open('w') as pgn,trace_path.open('w') as trace:
        for opening in ('sicilian_najdorf','ruy_lopez_closed','french_advance'):
            for side in chess.COLORS:
                b=chess.Board()
                for san in OPENINGS[opening].split():b.push_san(san)
                own=[];reversals=0;seen=Counter();seed='tal10-benchmark:'+opening+':'+str(side)
                replay=chess.Board();seen[' '.join(replay.fen().split()[:4])]+=1
                for m in b.move_stack:
                    replay.push(m);seen[' '.join(replay.fen().split()[:4])]+=1
                while not b.is_game_over(claim_draw=True) and b.ply()<100:
                    if b.turn==side:
                        u=policy.select(b,'blitz',seed)
                        m=chess.Move.from_uci(u)
                        assert m in b.legal_moves
                        if len(own)>0 and m.from_square==own[-1].to_square and m.to_square==own[-1].from_square:
                            reversals+=1
                        own.append(m)
                        trace.write(json.dumps({'opening':opening,'side':side,'ply':b.ply(),'fen':b.fen(),
                                                'uci':u,'stats':policy.last_stats})+'\n');trace.flush()
                    else:
                        pred=ref.net.predict_batch([PositionInput(b)])[0]
                        m=chess.Move.from_uci(winner(legal_distribution(b,pred)))
                    b.push(m);seen[' '.join(b.fen().split()[:4])]+=1
                end=b.outcome(claim_draw=True)
                game=chess.pgn.Game.from_board(b)
                game.headers.update(Event='Tal v10 behavior '+opening,White='Tal v10' if side else 'DSC native',
                                    Black='DSC native' if side else 'Tal v10',Result=end.result() if end else '*',
                                    Termination=end.termination.name if end else 'ply_cap')
                pgn.write(str(game)+'\n\n');pgn.flush()
                row={'opening':opening,'color':'white' if side else 'black','plies':b.ply(),'own_decisions':len(own),
                     'result':game.headers['Result'],'termination':game.headers['Termination'],
                     'immediate_own_move_reversals':reversals,'max_repeated_position':max(seen.values(),default=0)}
                records.append(row);print(json.dumps(row),flush=True)
                (output/'arena-report.json').write_text(json.dumps({'games':records,'mode':'blitz','cap':100,
                    'policy_sha256':sha(Path('tal/v10_policy.py')),'book_sampler_sha256':sha(Path('tal/v10_book.py')),
                    'opponent':'native greedy DSC-150M, same frozen checkpoint','limits':['Six diagnostics, not a calibrated strength rating.','Capped games are unfinished, not draws.']},indent=2)+'\n')


if __name__=='__main__':main()
