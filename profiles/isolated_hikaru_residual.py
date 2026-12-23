"""Validated, bounded Hikaru residual for an isolated offline practice opponent.

This module is a pure transformation of an already selected and WDL-checked
candidate pool. It is not a move-generation server, browser/client integration,
or runtime evaluator. The host standalone offline opponent must supply its
original fixed-pool weights and existing value pass; no model/engine call is
performed here. Default scope refuses activation.
"""
from dataclasses import dataclass
from math import fsum,isfinite,tanh
from pathlib import Path
import hashlib,json
import chess

LOCK_SHA="698e888de89f28ea596bef979648bba9a9eb299b94f584cf756d82da201be20b"
PHI=("offer","check","capture","enemy_half","storm","lift","linked","trade","quiet_cover",
     "zone","native_storm","rook_activity","bishop_activity","own_king_safety","unsafe",
     "native_gift","sustained_pressure","endgame_trade","endgame_activity","middlegame_zone","bias")
PIECE={None:0,chess.PAWN:1,chess.KNIGHT:3,chess.BISHOP:3,chess.ROOK:5,chess.QUEEN:9,chess.KING:100}
MAX_DELTA=.4; MAX_TILT=.8; TOL=.010

@dataclass(frozen=True)
class OfflinePracticeScope:
    offline_practice: bool=False
    profile: str="hiraku"
    target: int=3200
    control: str="bullet"
    mode: str="raw"
    effective_k: float=400
    reference_conditioning: bool=True
    mover_elo: int=2578
    opponent_elo: int=2578
    additional_prior: bool=False
    session: bool=False
    clock_conditioning: bool=False
    scheduled_move: bool=False
    opening_book: bool=False

    def accepts(self,board):
        return bool(self.offline_practice and self.profile=="hiraku" and self.target==3200
                    and self.control=="bullet" and self.mode=="raw" and self.effective_k==400
                    and self.reference_conditioning and self.mover_elo==2578 and self.opponent_elo==2578
                    and not self.additional_prior and not self.session and not self.clock_conditioning
                    and not self.scheduled_move and not self.opening_book and not board.move_stack
                    and board.fullmove_number>=9 and board.is_valid() and not board.is_game_over())

def load_frozen(path):
    raw=Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=LOCK_SHA:
        raise ValueError("unverified offline Hikaru profile coefficients")
    d=json.loads(raw)
    if tuple(d["features"])!=PHI or set(d["coefficients"])!=set(PHI):raise ValueError("wrong motif vector")
    w=tuple(float(d["coefficients"][k])for k in PHI)
    if not all(isfinite(v) and abs(v)<=.35 for v in w):raise ValueError("unbounded profile")
    return w

def features_for(board,uci,detail):
    move=chess.Move.from_uci(uci)
    side=board.turn;src,dst=move.from_square,move.to_square
    moving=board.piece_type_at(src);cost=PIECE[board.piece_type_at(dst)];value=PIECE[moving]
    after=board.copy(stack=False);after.push(move)
    rank=chess.square_rank(dst)if side else 7-chess.square_rank(dst)
    capture=board.is_capture(move);check=board.gives_check(move)
    offer=(moving!=chess.KING and any(value-cost>PIECE[after.piece_type_at(sq)]
                                      for sq in after.attackers(not side,dst)))
    extra=after.attacks(dst)-board.attacks(src)
    enemy_half=moving not in (chess.PAWN,chess.KING) and rank>=4
    storm=moving==chess.PAWN and chess.square_file(dst)>=5 and rank>=3
    lift=moving==chess.ROOK and chess.square_rank(src)==(0 if side else 7) and rank in (2,3)
    linked=moving==chess.PAWN and bool(after.attackers(side,dst)&after.pawns)
    trade=capture and cost>=3 and cost==value
    quiet=not check and not capture and bool(extra&chess.SquareSet(board.occupied_co[side]&~board.pawns))
    officers=(board.occupied&~(board.pawns|board.kings)).bit_count()
    end=officers<=4 or board.occupied.bit_count()<=10
    z=tanh(detail.hikaru_king_zone/26)
    return (float(offer),float(check),float(capture),float(enemy_half),float(storm),float(lift),float(linked),
            float(trade),float(quiet),z,tanh(detail.hikaru_pawn_storm/34),tanh(detail.hikaru_rook_activity/54),
            tanh(detail.hikaru_bishop_activity/65),detail.own_king_safety_delta/4.,float(detail.unsafe),
            min(1.,detail.tal_material_offer/3.),tanh(detail.tal_sustained_pressure/4),
            float(end and trade),float(end and enemy_half),z*float(not end),1.)

def apply(board,original_weights,native_details,original_wdl,gate,scope,coefs):
    """Pure original-pool style-weight adjustment. All uncertain states fail closed."""
    base=dict(original_weights)
    pool=set(base)
    if (not scope.accepts(board) or not gate or not gate.get("checked",0) or gate.get("busy")
            or gate.get("unavailable") or len(pool)<2 or len(pool)>6 or pool!=set(native_details)
            or pool!=set(original_wdl) or len(coefs)!=len(PHI)):
        return base
    if not all(isfinite(v)and abs(v)<=MAX_TILT for v in base.values()):return base
    if not all(isfinite(v)and 0<=v<=1 for v in original_wdl.values()):return base
    if not all(isfinite(v)and abs(v)<=.35 for v in coefs):return base
    if not all(board.is_legal(chess.Move.from_uci(u))for u in base):return base
    best=max(original_wdl.values())
    approved={u for u in pool if not native_details[u].unsafe and not native_details[u].tal_material_offer
              and original_wdl[u]>.5 and best-original_wdl[u]<=TOL}
    if not approved:return base
    out={}
    for u,w in base.items():
        delta=max(-MAX_DELTA,min(MAX_DELTA,fsum(x*y for x,y in zip(features_for(board,u,native_details[u]),coefs))))
        delta=max(0.,delta)if u in approved else min(0.,delta)
        out[u]=max(-MAX_TILT,min(MAX_TILT,w+delta))
    return out
