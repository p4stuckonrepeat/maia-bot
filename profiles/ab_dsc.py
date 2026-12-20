"""Offline single-position DSC v1 versus Maia profile speed/fidelity audit."""
import argparse
import json
import math
import os
from pathlib import Path
import random
import resource
from statistics import median, mean
from time import perf_counter

import chess

from .audit import NAMES, exclusions, games, panel, token
from .history import replay_position


def clock_category(headers):
    try:
        base, sep, increment = headers["TimeControl"].partition("+")
        base, increment = int(base), int(increment) if sep else 0
    except (KeyError, ValueError):
        return None
    estimate = base + 40 * increment
    return "bullet" if estimate < 180 else "blitz" if estimate < 600 else "rapid"


def measures(rows):
    if not rows:
        raise ValueError("No matching rows")
    values = sorted(r["ms"] for r in rows)
    return dict(positions=len(values), games=len({r["game"] for r in rows}),
                p50_ms=median(values), p95_ms=values[math.ceil(.95*len(values))-1],
                top1=mean(r["top1"] for r in rows), top6=mean(r["top6"] for r in rows),
                reference_nll=mean(r["nll"] for r in rows))


def rss_mb():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend",choices=("dsc-23m","maia-fp32","maia-packed"),required=True)
    parser.add_argument("--dsc-checkpoint",type=Path)
    parser.add_argument("--tal-pgn",type=Path)
    parser.add_argument("--hiraku-pgn",type=Path)
    parser.add_argument("--hiraku-control",choices=("bullet","blitz","rapid"),default="bullet")
    parser.add_argument("--exclude-pgn",action="append",type=Path,default=[])
    parser.add_argument("--games",type=int,default=12)
    parser.add_argument("--per-game",type=int,default=3)
    parser.add_argument("--min-ply",type=int,default=20)
    parser.add_argument("--seed",type=int,default=2027)
    parser.add_argument("--threads",type=int,default=2)
    a = parser.parse_args()
    if min(a.threads,a.games,a.per_game)<1 or a.min_ply<7:
        parser.error("positive threads/games/per-game and at least seven prior plies required")
    if a.backend=="dsc-23m" and (not a.dsc_checkpoint or not a.dsc_checkpoint.is_file()):
        parser.error("supply the verified local history checkpoint via --dsc-checkpoint")
    profiles={p:path for p,path in (("tal",a.tal_pgn),("hiraku",a.hiraku_pgn)) if path}
    if not profiles:
        parser.error("supply --tal-pgn and/or --hiraku-pgn")
    cpus=sorted(os.sched_getaffinity(0))[:a.threads]
    if len(cpus) != a.threads:
        parser.error("not enough available CPU cores")
    os.sched_setaffinity(0,cpus)
    used_games,used_positions=exclusions(a.exclude_pgn)
    if a.hiraku_pgn:
        used_games.update(g for h,_,g in games([a.hiraku_pgn]) if clock_category(h)!=a.hiraku_control)
    records=[]
    for p,path in profiles.items():
        sample=panel(path,NAMES[p],used_games,used_positions,a.seed,a.min_ply,a.games,a.per_game,history=True)
        if not sample:
            parser.error(f"no records for {p}; inspect PGN and clock controls")
        for fen,move,game,ply,phase,history in sample:
            board=replay_position(*history)
            if len(board.move_stack)!=7 or board.fen()!=fen or move not in board.legal_moves:
                raise ValueError("Invalid paired panel")
            records.append((p,fen,move.uci(),game,ply,phase,history,board))
    random.Random(a.seed).shuffle(records)
    peak_before=rss_mb()
    t0=perf_counter()
    import torch
    torch.set_num_threads(a.threads)
    torch.set_num_interop_threads(1)
    if a.backend=="dsc-23m":
        from chessds_dsc import DSC
        dsc=DSC.load("dsc-23m",checkpoint_path=a.dsc_checkpoint,device="cpu",local_files_only=True)
        if not dsc.uses_history:
            raise ValueError("Expected official history-conditioned DSC checkpoint")

        def predict(p,fen,h,board):
            pred=dsc.predict(board,white_elo=2600,black_elo=2600,
                   time_control="classical" if p=="tal" else a.hiraku_control,
                   rating_system="fide" if p=="tal" else "other",
                   venue="otb" if p=="tal" else "online",repetition=(False,False),
                   use_history=True)
            if pred.inputs.history_boards != 7 or pred.inputs.fen != fen:
                raise ValueError("DSC received different history or terminal FEN")
            return pred.moves
    else:
        from .policy import Policy
        maia=Policy(resident_fp32=a.backend=="maia-fp32")
        # Same resident two-profile roster as the deployed API.
        for p in ("tal","hiraku"):
            maia.load(p)

        def predict(p,fen,h,board):
            maia.logits.cache_clear()
            return {u:math.exp(v) for u,v in maia.logits(p,fen,h,use_opening_cache=False).items()}
    loaded=perf_counter()
    cold={}
    for p in profiles:
        row=next(r for r in records if r[0]==p)
        t=perf_counter()
        prob=predict(p,row[1],row[-2],row[-1])
        cold[p]=(perf_counter()-t)*1000
        if not prob:
            raise ValueError("Empty policy on first forward")
    out=[]
    for p,fen,move,game,ply,phase,h,board in records:
        started=perf_counter()
        prob=predict(p,fen,h,board)
        ranked=sorted(prob,key=lambda u:(-prob[u],u))
        elapsed=(perf_counter()-started)*1000
        if set(ranked)!={m.uci() for m in board.legal_moves} or any(not math.isfinite(x) or x<0 for x in prob.values()):
            raise ValueError(f"{a.backend} produced invalid policy")
        if not math.isclose(sum(prob.values()),1.,rel_tol=1e-4):
            raise ValueError(f"{a.backend} policy does not renormalize")
        out.append(dict(profile=p,game=game,ply=ply,phase=phase,top1=int(ranked[0]==move),
             top6=int(move in ranked[:6]),nll=-math.log(max(prob[move],1e-38)),ms=elapsed))
    print(json.dumps(dict(backend=a.backend, pinned_cpus=cpus, intra_threads=a.threads,
       seed=a.seed, history_plies=7, rating_inputs=2600, clocks={"tal":"classical","hiraku":a.hiraku_control},
       cold_python_import_plus_model_load_ms=(loaded-t0)*1000, first_forward_ms=cold,
       peak_rss_before_model_mb=peak_before, peak_process_rss_mb=rss_mb(),
       aggregate={p:measures([r for r in out if r["profile"]==p]) for p in profiles},
       panel_id=token(*(f"{r['profile']}:{r['game']}:{r['ply']}" for r in out)), rows=out),indent=2))


if __name__=="__main__":
    main()
