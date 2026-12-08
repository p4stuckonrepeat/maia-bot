"""Retrospective actor-relative attack transitions, tracked by piece lineage.

These are observed geometric proxies, not proof of intent, soundness, or
forced continuation. Future positions are labels only.
"""
from collections import Counter
import chess
import chess.pgn

from research.strategic_pilot import VALUE
from research.unseen_benchmark import phase

def zone_units(board,side,ids):
    king=board.king(not side)
    if king is None:return 0.,frozenset()
    zone=chess.BB_KING_ATTACKS[king]|chess.BB_SQUARES[king]
    hits=0;pieces=set(); kingmask=board.kings
    pins={};occupied=board.occupied_co[side]
    for sq in chess.scan_forward(zone):
        attacked=board.attackers_mask(side,sq)&occupied&~kingmask
        for p in chess.scan_forward(attacked):
            if p not in pins:pins[p]=int(board.pin_mask(side,p))
            if pins[p] & chess.BB_SQUARES[sq]:
                hits+=1; pieces.add(ids[p])
    return hits/20.,frozenset(pieces)

def mat(board,side):
    return sum(v*((board.pieces_mask(p,side)).bit_count()-(board.pieces_mask(p,not side)).bit_count()) for p,v in VALUE.items())

def carry_ids(b,m,ids):
    # Standard-chess only; original square provides a stable identity.
    if b.chess960:raise ValueError("standard castling only")
    if b.is_en_passant(m):
        ids.pop(m.to_square+(-8 if b.turn else 8))
    if b.is_castling(m):
        rank=chess.square_rank(m.from_square)
        rf,rt=(7,5) if b.is_kingside_castling(m) else (0,3)
        ids[chess.square(rt,rank)]=ids.pop(chess.square(rf,rank))
    ids[m.to_square]=ids.pop(m.from_square)

def game_rows(game,side):
    board=game.board()
    ids={s:s for s in board.piece_map()}
    states=[];decisions={}
    def snapshot():
        p,units=zone_units(board,side,ids)
        q,_=zone_units(board,not side,ids)
        return p,q,units,mat(board,side)
    for i,m in enumerate(game.mainline_moves()):
        if m not in board.legal_moves:raise ValueError("illegal game score")
        states.append(snapshot())
        if board.turn==side:
            check=board.gives_check(m);capture=board.is_capture(m)
            decisions[i]=dict(ply=i,phase=phase(board),forced=board.is_check(),
                check=check,capture=capture,quiet=not check and not capture,
                future_plies=0,legal_choices=board.legal_moves.count())
        carry_ids(board,m,ids)
        board.push(m)
    states.append(snapshot())
    result=game.headers["Result"]
    for i,r in decisions.items():
        p,q,users,m=states[i]
        p1,_,new,_=states[i+1]
        onset=p1-p>=.10-1e-8 and len(new)>=2 and bool(new-users)
        old=i-2
        lead=False
        if old in decisions:
            oldrow=decisions[old]; pp,_,a,_=states[old]; ph,_,b,_=states[old+1]
            lead=oldrow["quiet"] and (ph-pp>=.05-1e-8 or bool(b-a))
        future=len(states)-1-i
        observed=future>=6
        defended=[states[i+j] for j in (2,4,6)] if observed else []
        sustained=onset and observed and all(a[0]>=p+.075-1e-8 for a in defended)
        conserved=sustained and bool(new.intersection(*(a[2] for a in defended)))
        r.update(pressure=p,own_pressure=q,material=m,units=len(users),delta=p1-p,phase=r["phase"],
                 onset=bool(onset),persistent=bool(sustained),coherent=bool(conserved),
                 quiet_lead=bool(onset and lead),quiet_coherent=bool(conserved and lead),
                 deficit=bool(onset and observed and all(d[3]<=m-2 for d in defended)),
                 counterpressure=bool(onset and observed and all(d[1]>=q+.10-1e-8 for d in defended)),
                 early_terminal=bool(onset and future<6 and result!="*"),future_plies=future,
                 eligible=r["phase"]=="middlegame" and not r["forced"] and observed and r["legal_choices"]>1)
    return list(decisions.values())

COUNTS=("eligible","onset","persistent","coherent","quiet_lead","quiet_coherent","deficit","counterpressure","censored_onsets")

def counts(game,side):
    rows=game_rows(game,side)
    rr=[r for r in rows if r["eligible"]]
    return [len(rr),*(sum(bool(r[n]) for r in rr) for n in COUNTS[1:-1]),
            sum(r["phase"]=="middlegame" and not r["forced"] and r["onset"] and r["future_plies"]<6 for r in rows)]
