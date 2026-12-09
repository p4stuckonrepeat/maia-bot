"""Offline v6 historical-fixture benchmark. Never serve or request remote moves."""
import argparse,collections,hashlib,json,math,sys
from pathlib import Path
import numpy as np
import chess
import chess.pgn

CONF=3000
VALUES={1:1,2:3,3:3,4:5,5:9}
MOTIFS=('pressure','quiet_pressure','initiative','exposure','defense_relief')
TAGS=('actual_quiet_preparation','actual_sustained_deficit','actual_pressure_with_deficit')
CATS=('all','opening','middlegame','endgame','book_seen','out_of_book','late_out_of_book',
      'out_of_book_opening','out_of_book_middlegame','out_of_book_endgame','late_out_of_book_no_trainprefix','in_check',*TAGS)
RESULTS={'1-0','0-1','1/2-1/2'}
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def seq(g):return tuple(m.uci() for m in g.mainline_moves())
def fen(b):return ' '.join(b.fen().split()[:4])
def material(b,c):
    return sum(v*(b.pieces_mask(k,c).bit_count()-b.pieces_mask(k,not c).bit_count()) for k,v in VALUES.items())
def pressure(b,c):
    k=b.king(not c)
    if k is None:return 0
    return sum(b.attackers_mask(c,s).bit_count() for s in chess.scan_forward(chess.BB_KING_ATTACKS[k]|chess.BB_SQUARES[k]))
def phase(b):
    if b.fullmove_number<=15:return 'opening'
    return 'endgame' if (b.occupied&~(b.pawns|b.kings)).bit_count()<=6 else 'middlegame'
def read(path):
    if any(w in path.name.lower() for w in ('reserve','showcase')) or ('test' in path.name.lower() and path.name!='historical-test.pgn'):raise ValueError('only allowed development/screen scores')
    with path.open(encoding='utf-8-sig') as f:
        while g:=chess.pgn.read_game(f):
            b=g.board()
            if g.errors or g.headers.get('Result') not in RESULTS or b.fen()!=chess.STARTING_FEN:raise ValueError('malformed/nonstandard/uncompleted PGN')
            moves=list(g.mainline_moves())
            if not moves:raise ValueError('empty score')
            for m in moves:
                if m not in b.legal_moves:raise ValueError('illegal historical move')
                b.push(m)
            if (o:=b.outcome(claim_draw=False)) and o.result()!=g.headers['Result']:raise ValueError('result inconsistency')
            yield g
def actor(g,p='Tal'):
    hits=[c for c,k in [(True,'White'),(False,'Black')] if g.headers[k].split(',')[0].strip().lower()==p.lower()]
    if len(hits)!=1:raise ValueError('ambiguous actor')
    return hits[0]
def choose_games(path,n):
    # balanced role colors where available; order independent of scores or motifs
    groups=collections.defaultdict(list); seen=collections.defaultdict(list)
    for g in read(path):
        c=actor(g); ss=seq(g); ph=ss[:16]
        if any(s[:min(len(s),len(ss))]==ss[:min(len(s),len(ss))] for s in seen[ph]):raise ValueError('exact/truncated overlap')
        seen[ph].append(ss);gid=digest(('w:' if c else 'b:')+' '.join(ss))
        groups[c].append((gid,g,c))
    if sum(map(len,groups.values()))<=n:return sorted(groups[True]+groups[False],key=lambda t:t[0])
    chunks=[sorted(groups[c],key=lambda t:digest('v6-offline-screen-v1:'+t[0]))[:n//2+(c and n%2)] for c in (True,False)]
    return sorted(chunks[0]+chunks[1],key=lambda t:t[0])
def tags(pre,i,moves,side):
    if i+10>len(moves):return {k:None for k in TAGS}
    nowp=pressure(pre,side);nowm=material(pre,side);b=pre.copy(stack=False); ss={}
    m=moves[i]; quiet=not pre.is_capture(m) and not pre.gives_check(m)
    for j,u in enumerate(moves[i:i+10],1):
        b.push(u)
        if j in (2,4,6,10):ss[j]=(pressure(b,side),material(b,side))
    deficit=all(ss[j][1]<=nowm-2 for j in (2,4,6))
    return dict(actual_quiet_preparation=quiet and ss[10][0]>=nowp+3 and ss[4][1]>=nowm-1,
                actual_sustained_deficit=deficit,
                actual_pressure_with_deficit=deficit and all(ss[j][0]>=nowp+2 for j in (2,4,6)))
def motif(b,m,c):
    p=pressure(b,c); op=pressure(b,not c)
    quiet=not b.is_capture(m) and not b.gives_check(m)
    pc=b.piece_type_at(m.from_square); capture=b.piece_type_at(m.to_square) or int(b.is_en_passant(m))
    b.push(m)
    try:
        inc=pressure(b,c)-p; relief=op-pressure(b,not c)
        n=b.legal_moves.count()
        risk=pc in (2,3,4,5) and VALUES.get(pc,0)-VALUES.get(capture,0)>=2 and any(
            x.to_square==m.to_square and b.is_capture(x) for x in b.legal_moves)
        return dict(pressure=inc>=2,quiet_pressure=quiet and inc>=2,
                    initiative=inc>=2 and n<=12, exposure=bool(risk),
                    defense_relief=(op>=4 or not quiet) and relief>=2)
    finally:b.pop()
def get_rows(g,gid,side,window):
    b=g.board();moves=list(g.mainline_moves()); groups=collections.defaultdict(list)
    for i,m in enumerate(moves):
        if b.turn==side:groups[phase(b)].append(i)
        b.push(m)
    active=set()
    for ph,rr in groups.items():
        w=min(window,len(rr)); offset=int(digest(f'v6-phase-segment:{gid}:{ph}')[:10],16)%(len(rr)-w+1)
        active.update(rr[offset:offset+w])
    b=g.board()
    for i,m in enumerate(moves):
        if i in active:
            yield b.copy(stack=True),m,dict(game=gid,ply=i,color='white' if side else 'black', phase=phase(b),
                in_check=b.is_check(),is_late=i>=30,site=g.headers.get('Site'),event=g.headers.get('Event'),
                year=g.headers['Date'][:4],eco=g.headers.get('ECO'),historical=m.uci(),strata=confounds(b,side,g))
        b.push(m)
def confounds(b,side,g):
    year=g.headers['Date'][:4];m=material(b,side)
    return [int(year)//5 if year.isdigit() else -1,int(side),phase(b),int(m>=2)-int(m<=-2),
            int(pressure(b,side)>=4)+int(pressure(b,side)>=8),int(b.is_check())]
def inspect(book,b):
    if book is None:return {}
    return {u:n for u,n in book['white' if b.turn else 'black'].get(fen(b),{}).items() if n>0 and chess.Move.from_uci(u) in b.legal_moves}
def score(policy,board):
    # Optional wrapper contract: evaluate(board) may supply top move and a sorted
    # audited native shortlist in one inference. Never infer calibrated probability
    # from truncated mass. Only winner is mandatory.
    if hasattr(policy,'weights') and hasattr(policy,'raw_probs'):
        w=policy.weights(board)
        ranked=sorted((u for u in w if w[u]>0),key=lambda u:(-w[u],u))
        if not ranked:raise ValueError('empty native stylistic shortlist')
        return ranked[0],ranked,policy.raw_probs(board)
    if hasattr(policy,'evaluate'):
        d=policy.evaluate(board)
        if isinstance(d,dict):
            w=d.get('move') or d.get('uci')
            if w is None: raise ValueError('wrapper evaluate omitted winner')
            return str(w),d.get('ranked'),d.get('probs')
    return str(policy(board)),None,None
def pred_record(d,b,y,book,policy,g,side):
    p,ranked,probs=score(policy,b)
    legal={m.uci() for m in b.legal_moves}
    if p not in legal:raise ValueError('illegal model choice')
    z=chess.Move.from_uci(p)
    entries=inspect(book,b)
    review= min(entries,key=lambda u:(-entries[u],u)) if entries else p
    if ranked is not None and (not ranked or len(set(ranked))!=len(ranked) or not set(ranked)<=legal):
        raise ValueError('invalid wrapper ranked shortlist')
    if probs is not None and (not set(probs)<=legal or any(not math.isfinite(q) or q<0 for q in probs.values())):raise ValueError('invalid probabilities')
    lp=None
    if probs is not None and set(probs)==legal and all(q>0 for q in probs.values()) and abs(sum(probs.values())-1)<1e-4:
        lp=-math.log(probs[y.uci()])
    reference=tags(b,d['ply'],list(g.mainline_moves()),side)
    raw_winner=min(probs,key=lambda u:(-probs[u],u)) if probs is not None and set(probs)==legal else None
    return {**d,**reference,'policy_raw_maia':raw_winner,'policy_no_book':p,'policy_book_review':review,'source':'archive' if entries else 'model',
            'book_contains_historic':y.uci() in entries,'nll_if_full_native_distribution':lp,
            'historical_shortlist_rank':ranked.index(y.uci())+1 if ranked is not None and y.uci() in ranked else None,
            'shortlist_size':len(ranked) if ranked is not None else None,
            'actual_motifs':motif(b,y,side),'policy_motifs':motif(b,z,side)}
def eligible(r,c):
    if c=='all':return True
    if c in ('opening','middlegame','endgame'):return r['phase']==c
    if c=='book_seen':return r['source']=='archive'
    if c=='out_of_book':return r['source']=='model'
    if c=='late_out_of_book':return r['source']=='model' and r['is_late']
    if c=='late_out_of_book_no_trainprefix':return r['source']=='model' and r['is_late'] and r.get('shares_12ply_training_prefix') is False
    if c.startswith('out_of_book_'):return r['source']=='model' and r['phase']==c.removeprefix('out_of_book_')
    return bool(r[c])
def ratio_table(values,draw):
    out={}
    for k,rows in values.items():
        a=np.array(rows,dtype=float); a=a.reshape(-1,2)
        su,den=a.sum(0)
        if not den:out[k]={'n':0,'value':None,'95_ci':None};continue
        rr=a[draw].sum(1); ok=rr[:,1]>0
        out[k]={'n':int(den),'value':float(su/den),'95_ci':np.quantile(rr[ok,0]/rr[ok,1],[.025,.975]).tolist()}
        if k!='full_native_nll' and k!='nll_delta':out[k]['sum']=int(su)
    return out
def metrics(rows):
    by=collections.defaultdict(list)
    for r in rows:by[r['game']].append(r)
    draw=np.random.default_rng(1404).integers(len(by),size=(CONF,len(by)))
    result={}
    for c in CATS:
        table=collections.defaultdict(list)
        for group in by.values():
            rr=[r for r in group if eligible(r,c)]
            for p in ('policy_no_book','policy_book_review','policy_raw_maia'):
                aa=[r for r in rr if r[p] is not None]
                hits=[r['historical']==r[p] for r in aa]
                table[p].append((sum(hits),len(aa)))
                ww={r['ply']:i for i,r in enumerate(aa)}
                for n in (3,5):
                    w=[[ww.get(r['ply']+2*j,-1) for j in range(n)] for r in aa]
                    ok=[q for q in w if min(q)>=0 and len({aa[i]['phase'] for i in q})==1]
                    table[f'{p}_{n}'].append((sum(all(hits[i] for i in q) for q in ok),len(ok)))
            gg=[r for r in rr if r['policy_raw_maia'] is not None]
            table['styled_minus_raw_exact'].append((sum((r['policy_no_book']==r['historical'])-(r['policy_raw_maia']==r['historical']) for r in gg),len(gg)))
            table['archive_uplift_exact'].append((sum((r['policy_book_review']==r['historical'])-(r['policy_no_book']==r['historical']) for r in rr),len(rr)))
            for k in MOTIFS:
                for q in ('actual','policy'):
                    table[q+'_'+k].append((sum(r[q+'_motifs'][k] for r in rr),len(rr)))
                table['delta_'+k].append((sum(r['policy_motifs'][k]-r['actual_motifs'][k] for r in rr),len(rr)))
            valid=[r['nll_if_full_native_distribution'] for r in rr if r['nll_if_full_native_distribution'] is not None]
            table['full_native_nll'].append((sum(valid),len(valid)))
            sd=[r for r in rr if r['shortlist_size'] is not None]
            table['shortlist_coverage'].append((sum(r['historical_shortlist_rank'] is not None for r in sd),len(sd)))
        result[c]={'groups_with_positions':sum(any(eligible(r,c) for r in gr) for gr in by.values()),
                   'measures':ratio_table(table,draw)}
    return result
def paired_control(talrows, control, min_games=2):
    # Four-way screen set was era/color-balanced event-wise; using score-only
    # control actors only, not claiming v6 plays their identities.
    players=('Bronstein','Petrosian','Karpov')
    rr={k:collections.defaultdict(list) for k in ('Tal',*players)}
    for l in control.open():
        q=json.loads(l)
        if q['player'] not in players:continue
        g=chess.pgn.Game(headers={'Date':str(q['year'])+'.??.??','Result':q['result']})
        node=g
        for u in q['moves']:node=node.add_variation(chess.Move.from_uci(u))
        b=g.board(); c=q['color']=='white'
        for i,u in enumerate(g.mainline_moves()):
            if u not in b.legal_moves:raise ValueError('invalid control score')
            if b.turn==c:
                rr[q['player']][q['game_id']].append((tuple(confounds(b,c,g)),motif(b,u,c)))
            b.push(u)
    for r in talrows:
        rr['Tal'][r['game']].append((tuple(r['strata']),r['actual_motifs']))
    supports={k:collections.Counter(st for game in rows.values() for st in {p[0] for p in game}) for k,rows in rr.items()}
    terms=set.intersection(*[{st for st,n in c.items() if n>=min_games} for c in supports.values()])
    if not terms:return {'common_strata':0}
    ix={s:j for j,s in enumerate(sorted(terms))}
    vec={}
    for k,rows in rr.items():
        xx=np.zeros((len(rows),len(ix),len(MOTIFS)+1),dtype=np.int32)
        for i,g in enumerate(rows.values()):
            for s,m in g:
                if s in ix: xx[i,ix[s],0]+=1;xx[i,ix[s],1:]+=[m[a] for a in MOTIFS]
        vec[k]=xx[xx[:,:,0].sum(1)>0]
    tot={k:x.sum(0) for k,x in vec.items()}; w=tot['Tal'][:,0].astype(float);w/=w.sum()
    vals={k:x[:,1:]/x[:,0:1] for k,x in tot.items()}
    boots=collections.defaultdict(list);rng=np.random.default_rng(9285)
    for k,x in vec.items():
        for _ in range(CONF):
            s=x[rng.integers(len(x),size=len(x))].sum(0)
            p=s[:,0]>0
            boots[k].append(w[p]@(s[p,1:]/s[p,0:1])+w[~p]@vals[k][~p])
    out={}
    for k,v in vals.items():
        point=w@v
        out[k]={'games':len(vec[k]),'positions':int(tot[k][:,0].sum()),'tal_standardized_actual_rates':dict(zip(MOTIFS,point.tolist()))}
        if k!='Tal':
            d=np.array(boots['Tal'])-np.array(boots[k]); q=np.quantile(d,[.025,.975],axis=0)
            out[k]['Tal_minus_comparable']={m:[float((w@vals['Tal'])[i]-point[i]),float(q[0,i]),float(q[1,i])] for i,m in enumerate(MOTIFS)}
    return {'common_strata':len(ix),'match':'era bin/color/phase/material/actor pressure/check; each matched stratum has at least two games per actor; incomplete ratings and opening families not matched','historical_only':out}
def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--pgn',type=Path,required=True)
    a.add_argument('--role',choices=('dev','screen','historical-test','historical-external'),required=True);a.add_argument('--checkpoint',type=Path)
    a.add_argument('--book',type=Path,required=True);a.add_argument('--controls',type=Path)
    a.add_argument('--out',type=Path,required=True);a.add_argument('--n-games',type=int,default=12)
    a.add_argument('--turns-per-phase',type=int,default=5);a.add_argument('--threads',type=int,default=2)
    q=a.parse_args()
    if q.pgn.name!=q.role+'.pgn' or q.n_games<2 or not 1<=q.turns_per_phase<=12:a.error('use fixed named source roles and positive game/turn caps')
    derived=q.role in ('historical-test','historical-external')
    manifest=json.loads((q.pgn.parent/(q.role+'-manifest.json' if derived else 'manifest.json')).read_text())
    expected=manifest['historical_test_pgn_sha256'] if derived else manifest['parts'][q.role]['pgn_sha256']
    if sha(q.pgn)!=expected:raise ValueError('published score split checksum mismatch')
    book=json.loads(q.book.read_text())
    from research.v6_independent.model import load
    kw={'threads':q.threads,'book':False,'mode':'review'}
    if q.checkpoint is not None:kw['checkpoint_path']=str(q.checkpoint)
    policy=load(**kw)
    completed=choose_games(q.pgn,q.n_games)
    prior={r['id']:r.get('shares_12ply_training_prefix') for r in manifest.get('game_provenance',[])}
    if derived and not {x[0] for x in completed}<=set(prior):raise ValueError('published test provenance mismatch')
    q.out.mkdir(exist_ok=True,parents=True);rows=[]
    with (q.out/'historical-rows.jsonl').open('w') as f:
        for i,(gid,g,side) in enumerate(completed,1):
            for b,m,d in get_rows(g,gid,side,q.turns_per_phase):
                d['shares_12ply_training_prefix']=prior.get(gid)
                r=pred_record(d,b,m,book,policy,g,side);rows.append(r)
                f.write(json.dumps(r,allow_nan=False)+'\n')
            f.flush()
            print(q.role,i,len(completed),len(rows),flush=True)
    data={'sample_role':q.role,'games':len(completed),'positions':len(rows),'fens_known_to_exact_runtime_book':sum(r['source']=='archive' for r in rows),
          'checkpoint_sha256':sha(q.checkpoint) if q.checkpoint else None,'book_sha256':sha(q.book),'score_sha256':sha(q.pgn),
          'controls_sha256':sha(q.controls) if q.controls else None,'metrics':metrics(rows),
          'score_only_comparables':paired_control(rows,q.controls) if q.controls else None,
          'label_coverage':{k:sum(r[k] is not None for r in rows) for k in TAGS},
          'limits':['Fixed hash-order color-balanced historical game sample, at most one buffered contiguous own-turn segment per phase; no final reserve read. Upstream checkpoint training overlap unknown.',
                    'policy_no_book runs the pinned deterministic completed-review native shortlist path without archive; policy_book_review reconstructs exact v6 book lookup winner from positive legal FEN counts. Book-known is not out-of-book generalization. Practice is stochastic and is not estimated here.',
                    'Game-bootstrap CIs are descriptive with few independent games; not multiplied by individual-ply count. NLL abstains unless wrapper explicitly supplies a full normalized positive legal distribution.',
                    'Pressure is extra king-ring attacking links. Immediate quiet pressure does not prove a long plan. Initiative is pressure+low legal replies, not defense difficulty; exposure is immediate legal capture opportunity, not a mistake. Defense relief is reduction in links against the mover king.',
                    'Retrospective quiet preparation and deficits use only the recorded continuation as labels; no future information supplied to policy. Pressure under deficit is a compensation proxy only, not proof of soundness.']}
    (q.out/'historical-report.json').write_text(json.dumps(data,indent=2,allow_nan=False)+'\n')
if __name__=='__main__':main()
