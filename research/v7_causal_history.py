"""Causal history and aligned feature extraction for completed Tal PGNs."""
import chess
import torch

from research.strategic_pilot import king_pressure, material
from research.unseen_benchmark import phase, ranked, side_for
from research.v6_compensation_audit import candidates
from research.v6_historical_calibration import coordinated, features

HORIZONS = (4, 8, 16)

def snapshot(board, side):
    return (
        material(board, side) - material(board, not side),
        king_pressure(board, side), king_pressure(board, not side),
        coordinated(board, side), coordinated(board, not side),
    )

def history_vector(states):
    """Fixed-side prefix, including the current position; no future information."""
    now = states[-1]
    result = []
    for span in HORIZONS:
        ago = min(span, len(states) - 1)
        old = states[-1 - ago]
        half = states[-1 - ago // 2]
        window = states[-1 - ago:]
        result.extend((
            max(-1., min(1., (now[0] - old[0]) / 6)),
            now[1] - old[1], now[2] - old[2],
            (now[3] - old[3]) / 4, (now[4] - old[4]) / 4,
            half[1] - old[1], half[2] - old[2],
            max(s[1] for s in window) - now[1],
            ago / span,
        ))
    return torch.tensor(result, dtype=torch.float32)

def causal_row(board,side,states):
    """Describe candidates using a fixed-side position prefix only."""
    m,p,own_pressure,coord,_=states[-1]
    legal=sorted(u.uci() for u in board.legal_moves)
    f=torch.tensor([features(board,chess.Move.from_uci(u),m,p,coord)
                    for u in legal],dtype=torch.float32)
    ph=phase(board)
    ctx=torch.tensor([float(ph==x) for x in ("opening","middlegame","endgame")]
        + [float(board.is_check()),max(-1.,min(1.,m/9)),min(2.,p),
           min(2.,own_pressure),min(1.,len(legal)/50.)])
    return legal,dict(f=f,mask=f.max(0).values>f.min(0).values,ctx=ctx,
        hist=history_vector(states),phase=ph,forced=board.is_check(),
        fen_key=" ".join(board.fen().split()[:4]),material=m)

def position_rows(game, game_id):
    side = side_for(game, "Tal")
    board = game.board()
    states = []
    rows = []
    retrospective = {tag["ply"]: tag for _, _, tag in candidates(game)}
    for ply, played in enumerate(game.mainline_moves()):
        states.append(snapshot(board, side))
        if board.turn == side:
            legal,row=causal_row(board,side,states)
            tag=retrospective.get(ply,{})
            row.update(y=legal.index(played.uci()),ply=ply,game=game_id,
                       deficit=bool(tag.get("deficit")),quiet=bool(tag.get("quiet_preparation")))
            rows.append((board.copy(stack=True),legal,row))
        board.push(played)
    return rows

def collect(games, reference, batch=8):
    from chessds_dsc.predictor import PositionInput
    for gi, game in enumerate(games):
        rows = position_rows(game, gi)
        for start in range(0, len(rows), batch):
            part = rows[start:start+batch]
            predictions = reference.model.predict_batch([PositionInput(x[0]) for x in part])
            for (board, legal, row), pred in zip(part, predictions, strict=True):
                _, probability = ranked(reference, board, pred)
                if set(probability) != set(legal):
                    raise ValueError("foundation must score every legal move")
                row["z"] = torch.tensor([max(probability[u], 1e-12) for u in legal]).log()
        yield [r for _, _, r in rows]
