"""Development-only actual Tal offers not captured by observed loss mining."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path

import chess

from research.v6_tactical_dataset import adjudicate as judge
from research.v6_tactical_dataset.expansion import sacrifices as base
from research.v6_tactical_dataset.extract import BOOK_SHA, position_key
from tal.protocol import game_id

LIMIT=200
SEED='unsound-actual-unplayed-defence-v1'

def exclusions(paths):
    ids=set(); gameply=set(); fens=set()
    for p in paths:
        for l in p.read_text().splitlines():
            if not l.strip():continue
            r=json.loads(l)
            ids.add(r['id']);gameply.add((r['game_id'],r['ply']));fens.add(base.fen_key(r['fen']))
    if not ids:raise ValueError('prior actual-risk fixtures required')
    return ids,gameply,fens

def capture_square(b,m):
    if b.is_en_passant(m):return m.to_square-8 if b.turn else m.to_square+8
    return m.to_square

def cheap_exposure(b,move):
    """Worst legal capture of the newly moved piece after best immediate recapture, side-relative."""
    side=b.turn
    if b.is_castling(move):return 0,[],False,0
    before=judge.material(b,side); ring0=judge.king_ring(b,side)
    gives=b.gives_check(move); moved=move.to_square
    values=[]
    b.push(move)
    try:
        ring=judge.king_ring(b,side)-ring0
        if not gives and ring<2:return 0,[],gives,ring
        replies=[r for r in b.legal_moves if b.is_capture(r) and capture_square(b,r)==moved]
        for r in replies:
            options=[]
            b.push(r)
            try:
                options.append((judge.material(b,side),None))
                for x in list(b.legal_moves):
                    if b.is_capture(x) and capture_square(b,x)==r.to_square:
                        b.push(x)
                        try:options.append((judge.material(b,side),x.uci()))
                        finally:b.pop()
            finally:b.pop()
            rep=max(options,key=lambda x:(x[0],x[1] or ''))
            values.append((before-rep[0],r.uci(),rep[1]))
        worst=max((q[0] for q in values),default=0)
        return worst,values,gives,ring
    finally:
        b.pop()

def mine(path,guard,book,old,limit):
    ids,old_gameply,old_board=old
    seen_games=set();seen_positions=set()
    counts=Counter(); found=defaultdict(list)
    for g in base.games(path):
        c=base.tal_side(g)
        if c is None or g.errors or g.board().fen()!=chess.STARTING_FEN or (result:=base.outcome(g.headers['Result'],c)) is None:
            raise ValueError('unexpected unsafe source PGN game')
        moves=list(g.mainline_moves())
        uu=[m.uci() for m in moves]
        gid=game_id({'tal':c,'moves':uu})
        if gid in seen_games or gid not in guard: raise ValueError('duplicate/out-of-cohort game')
        seen_games.add(gid)
        counts['source_games']+=1
        b=g.board(); local=[]
        for ply,m in enumerate(moves):
            if b.turn==c and ply>=base.MIN_PLY:
                if ply in guard[gid]: counts['blocked_ply']+=1
                else:
                    counts['post_ply_24']+=1
                    fk=base.fen_key(b.fen());fid=base.hkey(SEED,gid,ply)
                    if fid in ids or (gid,ply) in old_gameply or fk in old_board:
                        counts['prior_id_or_exact_board']+=1
                    elif fk in seen_positions:
                        counts['duplicate_within_new_panel']+=1
                    else:
                        book_choices=book['white' if c else 'black'].get(position_key(b),{})
                        if any(v>0 and chess.Move.from_uci(u) in b.legal_moves for u,v in book_choices.items()):
                            counts['pinned_book_position']+=1
                        else:
                            risk,captures,check,ring=cheap_exposure(b,m)
                            if risk<judge.RISK_CP: counts['cheap_exposure_not_sufficient']+=1
                            else:
                                alt=base.alternative(b,m,fid)
                                if alt is None: counts['forced_only']+=1
                                else:
                                    seen_positions.add(fk)
                                    # No need to see the eventual human reply, beyond source game identity/outcome.
                                    local.append(dict(id=fid,game_id=gid,split='development',ply=ply,history=uu[:ply],
                                        fen=b.fen(),side='white' if c else 'black',actual=m.uci(),completed_game_outcome=result,
                                        alternatives=[{'move':m.uci(),'kind':'historical'},
                                            {'move':alt.uci(),'kind':'deterministic_same_board_control'}],
                                        tags=['actual_moved_piece_exposure'],primary_stratum='actual_moved_piece_exposure',
                                        observed={'material_delta_cp':{}},cheap={'loss_cp':risk,'candidate_captures':captures,
                                            'gave_check':check,'enemy_king_ring_delta':ring}))
            b.push(m)
        local.sort(key=lambda r:base.hkey(SEED,r['id'],'within-game'))
        counts['over_per_game_cap']+=max(0,len(local)-3)
        found[result].extend(local[:3])
    if set(guard)!=seen_games:raise ValueError('PGN/membership mismatch')
    for arr in found.values():arr.sort(key=lambda r:base.hkey(SEED,r['id'],'within-outcome'))
    out=[r for cls in ('loss','draw','win') for r in found[cls]][:limit]
    out.sort(key=lambda r:base.hkey(SEED,r['id'],'fixed-evaluation-order'))
    return out,dict(rejections=counts,available_by_outcome={k:len(v) for k,v in found.items()},
                    selected_by_outcome=Counter(r['completed_game_outcome'] for r in out))

def run(a):
    if a.workers not in (1,2) or not 1<=a.limit<=LIMIT:raise ValueError('max two workers and 200 rows')
    if judge.digest(a.stockfish)!=judge.STOCKFISH_SHA:raise ValueError('unexpected evaluator')
    proof=json.loads(a.manifest.read_text())
    part=proof['parts']['development']
    if (judge.digest(a.pgn)!=part['sha256'] or judge.digest(a.membership)!=part['membership_sha256']
        or judge.digest(a.book)!=BOOK_SHA):
        raise ValueError('unexpected PGN/membership/book')
    a.out.mkdir(exist_ok=True,parents=True)
    guard=base.membership(a.membership)
    fixture,selection=mine(a.pgn,guard,json.loads(a.book.read_text()),exclusions(a.exclude),a.limit)
    if not fixture:raise ValueError('empty cheap-exposure cohort; do not lower thresholds')
    for r in fixture:judge.validate(r)
    for i in range(a.workers):
        base.atom(a.out/f'sacrifices-fixtures-{i:02}.jsonl',base.jsonl_bytes(fixture[i::a.workers]))
    seal=dict(stage='prefilter frozen before engine labels',source_sha256=part['sha256'],membership_sha256=part['membership_sha256'],
              book_sha256=BOOK_SHA,manifest_sha256=judge.digest(a.manifest),prior_fixture_sha256s=[judge.digest(p) for p in a.exclude],
              rows=len(fixture),workers=a.workers,selection=selection,
              shards=[judge.digest(a.out/f'sacrifices-fixtures-{i:02}.jsonl') for i in range(a.workers)])
    base.atom(a.out/'sacrifices-seal.json',judge.payload(seal)+b'\n')
    print('sealed',len(fixture),selection,flush=True)
    todo=[(i,a.out/f'sacrifices-fixtures-{i:02}.jsonl',a.stockfish,a.out/f'sacrifices-scored-{i:02}.jsonl',h)
          for i,h in enumerate(seal['shards'])]
    with ProcessPoolExecutor(max_workers=a.workers) as e:list(e.map(base.score_shard,todo))
    base.report(a,seal)
    p=a.out/'sacrifices-report.json'
    ret=json.loads(p.read_text())
    ret['scope']='development only, independent cheap moved-piece exposure prefilter on actual Tal moves; excludes previous fixtures and boards, no human-line prefilter. Outcome-prioritized stress enrichment, not prevalence.'
    ret['selection']=selection
    base.atom(a.out/'unsound-actual-report.json',judge.payload(ret)+b'\n')
    p.unlink()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('pgn','manifest','membership','book','stockfish','out'):p.add_argument('--'+n,type=Path,required=True)
    p.add_argument('--exclude',type=Path,action='append',required=True)
    p.add_argument('--workers',type=int,default=2);p.add_argument('--limit',type=int,default=LIMIT)
    run(p.parse_args())
