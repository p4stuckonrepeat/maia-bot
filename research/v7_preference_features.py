"""Actor-relative board/action features for the independent preference expert."""
import chess
import torch

from research.strategic_pilot import king_pressure, material, VALUE
from research.v6_historical_calibration import coordinated
from research.v7_causal_history import causal_row, snapshot

ACTION_DIM=18
ACTION_NAMES=("pressure_delta","own_king_relief","coordination_delta",
    "enemy_coordination_relief","reply_mobility","check","capture","quiet",
    "material_delta","static_exposure","center_dest","center_gain","king_approach",
    "protected_pawn_gain","promotion","minor_development","pinned_destination","pawn_advance")

def center(u):
    return 3.5-max(abs(chess.square_file(u)-3.5),abs(chess.square_rank(u)-3.5))

def protected(board,side):
    pawns=board.pieces(chess.PAWN,side)
    return sum(bool(board.attackers(side,u)&pawns) for u in pawns)

def preference_row(board,side,states=None):
    if board.turn!=side:raise ValueError("features must be from the side to move")
    if states is None:states=[snapshot(board,side)]
    legal,row=causal_row(board,side,states)
    before=king_pressure(board,side); theirs=king_pressure(board,not side)
    coord=coordinated(board,side); coord_other=coordinated(board,not side)
    material_before=material(board,side)-material(board,not side)
    king=board.king(not side)
    pawn_protected=protected(board,side)
    a=[]
    for i,uci in enumerate(legal):
        m=chess.Move.from_uci(uci)
        piece=board.piece_type_at(m.from_square)
        check=board.gives_check(m); capture=board.is_capture(m)
        develop=piece in (chess.KNIGHT,chess.BISHOP) and chess.square_rank(m.from_square)==(0 if side else 7)
        pawn_advance=(chess.square_rank(m.to_square)-chess.square_rank(m.from_square))*(1 if side else -1)
        toward=(chess.square_distance(m.from_square,king)-chess.square_distance(m.to_square,king)) if king is not None else 0
        board.push(m)
        try:
            a.append([king_pressure(board,side)-before,theirs-king_pressure(board,not side),
                (coordinated(board,side)-coord)/4,(coord_other-coordinated(board,not side))/4,
                min(1.5,board.legal_moves.count()/45.),float(check),float(capture),float(not check and not capture),
                (material(board,side)-material(board,not side)-material_before)/9,float(row["f"][i,4]),
                center(m.to_square)/3.,(center(m.to_square)-center(m.from_square))/3.,toward/7.,
                (protected(board,side)-pawn_protected)/4,float(m.promotion is not None),float(develop),
                float(board.is_pinned(side,m.to_square)),pawn_advance/2. if piece==chess.PAWN else 0.])
        finally:board.pop()
    row["action"]=torch.tensor(a,dtype=torch.float32).reshape(len(legal),ACTION_DIM)
    row["player"]=True
    return legal,row
