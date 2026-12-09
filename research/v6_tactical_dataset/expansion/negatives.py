"""Model-conditioned hard-negative discovery on admitted development PGNs only."""
from collections import Counter, defaultdict
from itertools import zip_longest
import argparse
import json
from pathlib import Path
from types import SimpleNamespace
import chess
import chess.pgn
import torch

from research.v6_tactical_dataset import adjudicate
from research.v6_tactical_dataset.extract import BOOK_SHA, VALUE, recapture_cp, token
from research.v6_independent.historical import pressure
from research.v6_independent.tactical import material
from research.v6_independent.split_guard import identify, RESULTS, digest
from tal.protocol import game_id


def guarded(path):
    if any(w in str(path.resolve()).casefold() for w in ('qualif','reserve','holdout','external')):
        raise ValueError('hard-negative discovery is development-only')
    return path


def sealed(path,obj):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj,indent=2,allow_nan=False)+'\n')
    tmp.replace(path)


def pgns(path):
    with path.open(encoding='utf-8-sig') as f:
        while g:=chess.pgn.read_game(f):
            yield g


def role_input(root):
    root=guarded(root)
    file=root/'development.pgn'
    manifest=json.loads((root/'manifest.json').read_text())
    part=manifest['parts']['development']
    expected=part.get('pgn_sha256',part.get('sha256'))
    if expected!=digest(file): raise ValueError('development PGN failed corpus guard')
    membership_path=root/'development-membership.json'
    memb=json.loads(membership_path.read_text())
    if isinstance(memb,dict):
        if isinstance(memb.get('development'),list): memb=memb['development']
        elif isinstance(memb.get('games'),list): memb=memb['games']
        elif isinstance(memb.get('membership'),list): memb=memb['membership']
        else: memb=[v|{'id':k} for k,v in memb.items() if isinstance(v,dict)]
    ids={r['id']:r for r in memb}
    if not ids or len(ids)!=len(memb): raise ValueError('membership set malformed')
    expected_sidecar=part.get('membership_sha256',part.get('sidecar_sha256'))
    if expected_sidecar is not None and expected_sidecar!=digest(membership_path): raise ValueError('membership sidecar SHA mismatch')
    return file,ids,part


def opportunity(b, m, p0, m0):
    before_piece=VALUE.get(b.piece_type_at(m.from_square),0)
    captured=100 if b.is_en_passant(m) else VALUE.get(b.piece_type_at(m.to_square),0)
    promoted=VALUE.get(m.promotion,100)-100 if m.promotion else 0
    moved=VALUE.get(m.promotion,0) if m.promotion else before_piece
    if moved<captured+promoted+200:
        return None
    b.push(m)
    try:
        # Guard only excludes impossible opponent captures. Pinned pieces may
        # appear as attackers but are rejected by the subsequent legal probe.
        if not b.attackers_mask(b.turn,m.to_square): return None
        loss=recapture_cp(b,not b.turn,m.to_square,m0,m0+captured+promoted)
        if loss<200: return None
        inc=pressure(b,not b.turn)-p0
        check=b.is_check()
        if not check and inc<2: return None
        return {'move':m.uci(),'cheap_loss_cp':int(loss),'delta_pressure':int(inc),'check':bool(check)}
    finally:
        b.pop()


def scans(root, cap, book, rotations=4):
    file,members,_=role_input(root)
    stats=Counter(); potential=defaultdict(list); seen=set()
    for g in pgns(file):
        item=identify(g)
        if item is None or g.errors or g.headers['Result'] not in RESULTS: raise ValueError('inadmissible source game')
        gid=game_id(item); src=members.get(gid)
        if src is None or gid in seen: raise ValueError('source is not the sealed member set')
        seen.add(gid)
        blocked=src['blocked_plies']
        if not isinstance(blocked,list) or any(type(i) is not int or i<0 for i in blocked): raise ValueError('invalid blocked ply list')
        blocked=set(blocked)
        side=item['tal']; loss=g.headers['Result']==('0-1' if side else '1-0')
        stats['source_games']+=1; stats['source_losses']+=int(loss)
        b=g.board(); moves=list(g.mainline_moves())
        for ply,m in enumerate(moves):
            if b.turn==side:
                stats['all_tal_turns']+=1
                if ply in blocked:
                    stats['blocked_turns_skipped_before_features']+=1
                elif 24<=ply<=110 and ply+1<len(moves) and not b.is_check():
                    legal=list(b.legal_moves)
                    k=' '.join(b.fen().split()[:4])
                    known=book['white' if side else 'black'].get(k)
                    if len(legal)>=5 and not known:
                        stats['eligible_checked']+=1
                        p0=pressure(b,side); m0=material(b,side)
                        b.push(m); b.push(moves[ply+1])
                        exposed=material(b,side)-m0<=-200
                        b.pop(); b.pop()
                        if not exposed and opportunity(b,m,p0,m0) is None:
                            risk=[v for u in legal if u!=m and (v:=opportunity(b,u,p0,m0)) is not None]
                            if risk:
                                stats['geometric_boards']+=1
                                potential[gid].append({'id':token('hard-expansion-v1',gid,ply)[:24],'game_id':gid,
                                    'split':'development','ply':ply,'history':[x.uci() for x in b.move_stack],
                                    'fen':b.fen(),'side':'white' if side else 'black','actual':m.uci(),
                                    'tal_loss':loss,'exposure':src.get('origin','unknown'),
                                    'qualifying_moves':risk})
            b.push(m)
    if seen!=set(members): raise ValueError('PGN/membership set mismatch')
    for gg in potential.values():
        gg.sort(key=lambda r:r['id'])
    # Round-robin across games, sampling intentionally loss-enriched but not loss-only.
    by={flag:sorted([g for g,v in potential.items() if v[0]['tal_loss']==flag]) for flag in (True,False)}
    chosen=[]; keys=set()
    for turn in range(rotations):
        groups=[[potential[g][turn] for g in by[flag] if len(potential[g])>turn] for flag in (True,False)]
        losses,other=groups
        queue=[]
        for i in range(max(len(other)*2,len(losses))):
            if i<len(losses): queue.append(losses[i])
            if i%2==0 and i//2<len(other): queue.append(other[i//2])
        for r in queue:
            k=' '.join(r['fen'].split()[:4])
            if k not in keys:
                keys.add(k);chosen.append(r)
            if len(chosen)>=cap: return chosen,stats
    return chosen,stats


def board(r):
    b=chess.Board()
    for u in r['history']: b.push_uci(u)
    if b.fen()!=r['fen']: raise ValueError('scout replay mismatch')
    return b


def batches(policy, rows, batch=16):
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
            accepted=[]
            for i,b in enumerate(bb):
                mask=get_legal_moves_mask(b,policy.indices)
                ids={policy.indices[u if b.turn else mirror_move(u)]:u for u in sorted(m.uci() for m in b.legal_moves)}
                if set(ids)!=set(torch.where(mask)[0].tolist()): raise ValueError('batched legal support mismatch')
                prob=z[i].float().masked_fill(~mask,float('-inf')).softmax(-1)
                top=[ids[j] for j in torch.topk(prob,min(8,len(ids))).indices.tolist()]
                raw={u:float(prob[j]) for j,u in ids.items()}
                if start==0 and i<4:
                    legacy,expected=policy._score(b)
                    delta=max(abs(legacy[k]-raw[k]) for k in legacy)
                    if expected!=top or delta>1e-6:
                        print('OPTIMIZATION REJECTED batch did not reproduce unchanged odds/top8',
                              f'delta={delta:.8g}','top8_same',expected==top,flush=True)
                        break
                accepted.append((rows[start+i],raw,top))
            if len(accepted)!=len(bb):
                # No partial batch output; score the whole cohort with unchanged reference.
                for j,r in enumerate(rows):
                    raw,top=policy._score(board(r))
                    yield r,raw,top
                    if j%50==0: print('exact single-board fallback',j+1,len(rows),flush=True)
                return
            if start==0: print('batched parity passed 4 unchanged single-board scores',flush=True)
            yield from accepted
            if (start//batch)%4==0:
                print('neural scout',min(start+batch,len(rows)),len(rows),flush=True)


def blind(r,marks):
    # No checkpoint rankings, probabilities, cheap risk, outcome, game tags or exposure flags.
    return {k:r[k] for k in ('id','game_id','split','ply','history','fen','side','actual')} | {
       'alternatives':[{'move':r['actual'],'kind':'historical'}]+[{'move':v['move'],'kind':'material_offer'} for v in marks]}


def classify(scout, oracle):
    findings=[]; counts=Counter()
    for r,o in zip_longest(scout,oracle):
        if r is None or o is None or r['id']!=o['id'] or r['game_id']!=o['game_id']:
            raise ValueError('scout and blind adjudication do not align')
        actual=o['alternatives'][r['actual']]
        for alt in r['offers']:
            result=o['alternatives'][alt['move']]
            strong=result['label']=='refuted_material_risk' and actual['quality']=='viable'
            counts['adjudicated_credible_offers']+=1
            counts['adjudicated_from_tal_losses']+=int(r['tal_loss'])
            counts['strict_refuted_offer']+=int(result['label']=='refuted_material_risk')
            counts['viable_historical_with_strict_refuted_offer']+=int(strong)
            counts['from_loss_hard_confirmed']+=int(strong and r['tal_loss'])
            if strong:
                findings.append({'id':r['id'],'game_id':r['game_id'],'move':alt['move'],'actual':r['actual'],
                                 'tal_loss':r['tal_loss'],'raw_probability':alt['raw_probability'],
                                 'regret':result['regret'],'actual_regret':actual['regret'],
                                 'stable_material_loss_h6':result['stable_material_loss_h6'],
                                 'prior_v2_exposure':r['exposure']})
    counts['hard_confirmed_distinct_games']=len({r['game_id'] for r in findings})
    counts['hard_confirmed_distinct_boards']=len({r['id'] for r in findings})
    return dict(counts),findings


def lines(path):
    return [json.loads(x) for x in path.read_text().splitlines()]


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('corpus','out','checkpoint','stockfish'): p.add_argument('--'+n,type=Path,required=True)
    p.add_argument('--cap',type=int,default=420)
    p.add_argument('--batch',type=int,default=16)
    a=p.parse_args(argv)
    if not 4<=a.cap<=500 or not 1<=a.batch<=24: p.error('invalid finite scout budget')
    from research.v6_independent import model
    bp=model.REPO/'book-tal.json'
    if digest(bp)!=BOOK_SHA: raise ValueError('opening book pin mismatch')
    a.out.mkdir(parents=True,exist_ok=False)
    candidates,stats=scans(a.corpus,a.cap,json.loads(bp.read_text()))
    print('prescreen',len(candidates),dict(stats),flush=True)
    if not candidates: raise ValueError('no eligible geometric exposure')
    policy=model.load(a.checkpoint,threads=2,mode='review',style=True,book=False)
    scout=[]; oracle_input=[]
    for r,raw,top in batches(policy,candidates,a.batch):
        offered=[dict(q,raw_probability=raw[q['move']],raw_rank=top.index(q['move'])+1)
                 for q in r['qualifying_moves'] if q['move'] in top and raw[q['move']]>=.01]
        ranked=sorted(offered,key=lambda q:(-q['raw_probability'],q['move']))[:2]
        if ranked:
            scout.append({k:v for k,v in r.items() if k!='qualifying_moves'}|{'offers':ranked})
            oracle_input.append(blind(r,ranked))
    for fn,data in [('scout.jsonl',scout),('oracle-fixtures.jsonl',oracle_input)]:
        with (a.out/fn).open('x') as out:
            for r in data: out.write(json.dumps(r,separators=(',',':'),allow_nan=False)+'\n')
    seal={'scouting_counts':dict(stats),'neural_checked_boards':len(candidates),
          'neural_checked_losses':sum(r['tal_loss'] for r in candidates),
          'credible_fixture_boards':len(scout),'credible_fixture_losses':sum(r['tal_loss'] for r in scout),
          'matches_at_least_one_percent_pairs':sum(len(r['offers']) for r in scout),
          'model_sha256':model.SHA,'oracle_fixture_sha256':digest(a.out/'oracle-fixtures.jsonl'),
          'scout_sha256':digest(a.out/'scout.jsonl'),
          'batching':'Matching top8/all legal tolerance required on first four; otherwise single-board frozen scorer for whole cohort.',
          'scope':'Scouting conditioned on reference Maia and deliberate loss enrichment; not independent qualification or a population rate.'}
    sealed(a.out/'scout.manifest.json',seal)
    print('freeze before blind oracle',seal,flush=True)
    report=seal.copy()
    if scout:
        args=SimpleNamespace(stockfish=a.stockfish,fixtures=a.out/'oracle-fixtures.jsonl',out=a.out/'oracle',
            fixture_sha256=seal['oracle_fixture_sha256'],lo_nodes=12000,hi_nodes=60000,max_fixtures=a.cap)
        adjudicate.run(args)
        rp=json.loads((args.out/'report.json').read_text())
        if digest(a.out/'scout.jsonl')!=seal['scout_sha256'] or rp['fixture_sha256']!=seal['oracle_fixture_sha256']:
            raise ValueError('data changed between discovery and engine comparison')
        report['result'],findings=classify(scout,lines(args.out/'adjudications.jsonl'))
        sealed(a.out/'confirmed.json',findings)
        report['adjudication_sha256']=rp['adjudication_sha256']
    sealed(a.out/'report.json',report)
    print('report',report,flush=True)

if __name__=='__main__':main()
