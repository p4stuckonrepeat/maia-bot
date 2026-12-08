"""Offline-only, color-paired matched opening rollouts; no service or external calls."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import random

import chess
import chess.engine
import chess.pgn
import numpy as np
import torch

from research.unseen_benchmark import ranked, read_games
from research.v6_historical_calibration import NAMES
from research.v7_causal_history import causal_row, snapshot
from research.v7_causal_candidate import Candidate
from research.v7_causal_benchmark import load_v6_adapter
from research.v7_completed_style_audit import counts

OPENINGS = {
    "sicilian_najdorf": "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6",
    "ruy_lopez_closed": "e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7",
    "french_advance": "e4 e6 d4 d5 e5 c5 c3 Nc6 Nf3 Qb6",
    "caro_kann_advance": "e4 c6 d4 d5 e5 Bf5 Nf3 e6 Be2 c5",
    "queens_gambit_declined": "d4 d5 c4 e6 Nc3 Nf6 Bg5 Be7 e3 O-O",
    "kings_indian_classical": "d4 Nf6 c4 g6 Nc3 Bg7 e4 d6 Nf3 O-O",
    "nimzo_indian_classical": "d4 Nf6 c4 e6 Nc3 Bb4 Qc2 O-O a3 Bxc3+",
    "english_symmetrical": "c4 c5 Nc3 Nc6 g3 g6 Bg2 Bg7 Nf3 Nf6",
}

def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def dump(path, obj):
    with path.open("x") as f:
        json.dump(obj, f, indent=2, allow_nan=False)
        f.write("\n")

class Fixture:
    def __init__(self, opening, side):
        self.opening, self.side = opening, side
        self.board = chess.Board()
        self.states = [snapshot(self.board, side)]
        for san in OPENINGS[opening].split():
            self.push(self.board.parse_san(san))
        self.prefix = [m.uci() for m in self.board.move_stack]
        self.counts = defaultdict(lambda: np.zeros((len(NAMES), 2), dtype=np.int64))
        self.early = defaultdict(lambda: np.zeros((len(NAMES), 2), dtype=np.int64))
        self.decisions = 0
        self.coach_calls = 0

    def push(self, move):
        if move not in self.board.legal_moves:
            raise ValueError(f"{self.opening}: illegal ply")
        self.board.push(move)
        self.states.append(snapshot(self.board, self.side))

    def observe(self, row, idx):
        self.decisions += 1
        if row["phase"] == "opening":
            return
        bal = row["material"]
        k = (row["phase"], row["forced"], "behind" if bal <= -2 else "ahead" if bal >= 2 else "balanced")
        for table in (self.counts, self.early) if self.decisions <= 25 else (self.counts,):
            table[k][:, 0] += row["mask"].numpy()
            table[k][:, 1] += (row["f"][idx] * row["mask"]).numpy().astype(np.int64)

    def finish(self, arm, outcome, f):
        game = chess.pgn.Game.from_board(self.board)
        name = f"Tal research {arm}"
        game.headers.update(Event=f"Matched offline rollout: {self.opening}",
            White=name if self.side else "Stockfish 17.1",
            Black="Stockfish 17.1" if self.side else name,
            Result=outcome.result() if outcome else "*")
        color = "white" if self.side else "black"
        reason = outcome.termination.name if outcome else "cap_unfinished"
        game.headers["Termination"] = reason
        print(game, file=f, end="\n\n", flush=True)
        return dict(opening=self.opening, color=color, result=game.headers["Result"],
            reason=reason, prefix=self.prefix, plies=self.board.ply(),
            continuation_plies=self.board.ply()-len(self.prefix), policy_turns=self.decisions, coach_calls=self.coach_calls,
            late=[[list(k), v.tolist()] for k,v in sorted(self.counts.items())],
            early_late=[[list(k), v.tolist()] for k,v in sorted(self.early.items())])

def run(a):
    from chessds_dsc.predictor import PositionInput
    from server import FrozenPolicy
    ref = FrozenPolicy(a.assets, a.threads)
    policy = None
    if a.arm == "v6_internal":
        load_v6_adapter(ref, a.v6_internal)
    elif a.arm == "v7_pairs":
        policy = Candidate.load(a.model)
    elif a.arm == "counterfactual":
        from research.v7_counterfactual_fit import CounterfactualFit
        from research.v7_counterfactual_features import CounterfactualEngine
        policy = CounterfactualFit.load(a.model)
        from contextlib import ExitStack
        stack = ExitStack()
        coach = stack.enter_context(CounterfactualEngine(a.stockfish))
        load_v6_adapter(ref,a.v6_internal)
    a.output.mkdir(parents=True, exist_ok=True)
    tag = a.arm + a.suffix
    fixtures = [Fixture(o,side) for o in (a.opening or OPENINGS) for side in chess.COLORS]
    if a.color:
        fixtures = [g for g in fixtures if g.side == (a.color=="white")]
    results = []
    with chess.engine.SimpleEngine.popen_uci(str(a.stockfish)) as engine, (a.output/(tag+".pgn")).open("x") as f:
        engine.configure({"Threads":1,"Hash":32})
        engine_name = engine.id["name"]
        while fixtures:
            next_fixtures = []
            for g in fixtures:
                outcome = g.board.outcome(claim_draw=True)
                if outcome or g.board.ply() >= a.cap:
                    r=g.finish(a.arm, outcome, f)
                    results.append(r)
                    print(tag, r["opening"],r["color"],r["result"],r["reason"],r["plies"],flush=True)
                else:
                    if g.board.turn != g.side:
                        reply=engine.play(g.board,chess.engine.Limit(nodes=a.nodes),game=object()).move
                        g.push(reply)
                    outcome=g.board.outcome(claim_draw=True)
                    if outcome or g.board.ply() >= a.cap:
                        r=g.finish(a.arm,outcome,f)
                        results.append(r)
                        print(tag,r["opening"],r["color"],r["result"],r["reason"],r["plies"],flush=True)
                    else:
                        next_fixtures.append(g)
            for i in range(0,len(next_fixtures),a.batch):
                batch=next_fixtures[i:i+a.batch]
                predictions=ref.model.predict_batch([PositionInput(g.board) for g in batch])
                for g,pred in zip(batch,predictions,strict=True):
                    legal,row=causal_row(g.board,g.side,g.states)
                    _,p=ranked(ref,g.board,pred)
                    if set(p)!=set(legal):
                        raise ValueError("policy/board legal mask mismatch")
                    row["z"]=torch.tensor([max(p[u],1e-12) for u in legal]).log()
                    with torch.no_grad():
                        if a.arm == "counterfactual":
                            # Each move can gain or lose at most policy.cap. A greater
                            # raw margin certifies the same greedy pick without search.
                            z=row["z"]
                            top=z.topk(min(2,len(legal))).values
                            if len(top)==2 and float(top[0]-top[1]) <= 2*policy.cap + 1e-6:
                                row=coach.add(g.board,legal,row)
                                g.coach_calls += 1
                                idx=int(policy(row).argmax())
                            else:
                                idx=int(z.argmax())
                        else:
                            idx=int((row["z"] if policy is None else policy(row)).argmax())
                    g.observe(row,idx)
                    g.push(chess.Move.from_uci(legal[idx]))
            fixtures=next_fixtures
    if a.arm=="counterfactual":
        stack.close()
    dump(a.output/(tag+".json"),dict(arm=a.arm,games=results,engine=engine_name,
        engine_sha256=digest(a.stockfish),nodes=a.nodes,cap=a.cap,batch=a.batch,threads=a.threads,
        config_sha256=digest(a.assets/"dsc-150m-v1.json"),weights_sha256=digest(a.assets/"dsc-150m-v1.safetensors"),
        model_sha256=digest(a.model) if a.model else None,
        adapter_sha256=digest(a.v6_internal) if a.arm in {"v6_internal","counterfactual"} else None))

def rate(table, historical, eligible, idx):
    if not eligible or any(k not in table or table[k][idx,0]==0 for k in eligible):
        return None
    weights = [historical[k][idx,0] for k in eligible]
    return float(sum(w*table[k][idx,1]/table[k][idx,0] for k,w in zip(eligible,weights))/sum(weights))

def aggregate(games, field):
    out=defaultdict(lambda: np.zeros((len(NAMES),2),dtype=np.int64))
    for g in games:
        for key, value in g[field]:
            out[tuple(key)]+=value
    return dict(out)

def paired_stats(arms, historical, field, min_support, reps, seed):
    openings=sorted({g["opening"] for gs in arms.values() for g in gs})
    by_opening={n:{o:[g for g in gs if g["opening"]==o] for o in openings} for n,gs in arms.items()}
    rng=random.Random(seed)
    draws=[rng.choices(openings,k=len(openings)) for _ in range(reps)] if len(openings)>=5 else []
    totals={n:aggregate(gs,field) for n,gs in arms.items()}
    motifs={}
    for i, name in enumerate(NAMES):
        eligible=[k for k in sorted(historical) if k[0]!="opening" and historical[k][i,0]>=min_support
            and all(k in t and t[k][i,0]>=min_support for t in totals.values())]
        h=rate(historical,historical,eligible,i)
        estimates={}
        def get(arm,sample):
            return rate(aggregate([g for o in sample for g in by_opening[arm][o]],field),historical,eligible,i)
        for n,t in totals.items():
            est=rate(t,historical,eligible,i)
            estimate={"rate":est,"matched_opportunities":int(sum(t[k][i,0] for k in eligible)),
                "all_opportunities":int(sum(v[i,0] for v in t.values())),
                "supporting_opening_families":sum(any(k in tab and tab[k][i,0] for k in eligible)
                    for tab in [aggregate(gs,field) for gs in by_opening[n].values()])}
            if h is not None and n!="foundation" and "foundation" in totals:
                base=rate(totals["foundation"],historical,eligible,i)
                vals=[]
                for sample in draws:
                    b,c=get("foundation",sample),get(n,sample)
                    if b is not None and c is not None:
                        vals.append(abs(c-h)-abs(b-h))
                estimate.update(delta_absolute_style_gap_vs_foundation=abs(est-h)-abs(base-h),
                    bootstrap_95ci=list(np.quantile(vals,[.025,.975])) if len(vals)>=max(100,.8*reps) else None,
                    valid_bootstrap_replicates=len(vals))
            if h is not None and n=="counterfactual" and "v6_internal" in totals:
                base=rate(totals["v6_internal"],historical,eligible,i)
                both=[]
                for sample in draws:
                    b,c=get("v6_internal",sample),get(n,sample)
                    if b is not None and c is not None:
                        both.append((c-b,abs(c-h)-abs(b-h)))
                def ci(col):
                    return list(np.quantile([x[col] for x in both],[.025,.975])) if len(both)>=max(100,.8*reps) else None
                estimate["paired_vs_v6_internal"]={
                    "rate_delta":est-base,"rate_delta_95ci":ci(0),
                    "absolute_style_gap_delta":abs(est-h)-abs(base-h),"absolute_style_gap_delta_95ci":ci(1),
                    "valid_bootstrap_replicates":len(both)}
            estimates[n]=estimate
        motifs[name]={"fixed_strata":[list(x) for x in eligible],"historical_rate":h,
            "historical_matched_opportunities":int(sum(historical[k][i,0] for k in eligible)),
            "arms":estimates}
    return motifs

def summarize(a):
    all_runs=[json.loads(p.read_text()) for p in a.inputs]
    pinned=("engine_sha256","nodes","cap","batch","threads","config_sha256","weights_sha256")
    if len({tuple(r[k] for k in pinned) for r in all_runs})!=1:
        raise ValueError("mismatched referee/foundation/settings")
    arms=defaultdict(list)
    arm_pin={}
    for r in all_runs:
        signature=r["model_sha256"],r["adapter_sha256"]
        if arm_pin.setdefault(r["arm"],signature)!=signature:
            raise ValueError("sharded runs for one arm use different inputs")
        arms[r["arm"]].extend(r["games"])
    def fixture(g):
        return g["opening"],g["color"],tuple(g["prefix"])
    keys=[set(map(fixture,gs)) for gs in arms.values()]
    if any(len(unq)!=len(gs) for unq,gs in zip(keys,arms.values(),strict=True)):
        raise ValueError("duplicate fixture")
    common=set.intersection(*keys)
    if not common or any(k!=common for k in keys):
        raise ValueError("all arms must score the exact same fixed fixtures")
    arms={n:[g for g in gs if fixture(g) in common] for n,gs in arms.items()}
    historic_rows=[counts(g,"Tal") for g in read_games(a.historical_pgn)]
    historical=aggregate([dict(late=[[k,v] for k,v in g.items()]) for g in historic_rows],"late")
    completed={f for f in common if all(any(fixture(g)==f and g["result"]!="*" for g in gs) for gs in arms.values())}
    completed_pairs={o for o in {f[0] for f in completed}
        if {f[1] for f in completed if f[0]==o}=={"white","black"}}
    complete_only={n:[g for g in gs if fixture(g) in completed and g["opening"] in completed_pairs]
                    for n,gs in arms.items()}
    def outcomes(gs):
        w=sum(g["result"]==("1-0" if g["color"]=="white" else "0-1") for g in gs)
        d=sum(g["result"]=="1/2-1/2" for g in gs)
        c=sum(g["result"]=="*" for g in gs)
        return dict(win=w,draw=d,loss=len(gs)-w-d-c,capped=c,
                    recorded_policy_turns=sum(g["policy_turns"] for g in gs),
                    evaluated_coach_turns=sum(g.get("coach_calls",0) for g in gs))
    report=dict(pinned={k:all_runs[0][k] for k in pinned},historical_sha256=digest(a.historical_pgn),
      arm_model_hashes=arm_pin,historical_games=len(historic_rows),bootstrap_reps=a.reps,seed=a.seed,minimum_stratum_support=a.min_support,
      matches_per_arm=len(common),opening_families=sorted({f[0] for f in common}),
      completions_common_all_arms=len(completed), complete_color_paired_families=sorted(completed_pairs),
      outcomes={n:outcomes(gs) for n,gs in arms.items()},
      games=arms,style_all_recorded=paired_stats(arms,historical,"late",a.min_support,a.reps,a.seed),
      style_first_25_policy_turns=paired_stats(arms,historical,"early_late",a.min_support,a.reps,a.seed),
      style_common_completed=paired_stats(complete_only,historical,"late",a.min_support,a.reps,a.seed),
      limits=["No game replay or position recommendation service. Fixed openings not sampled from all historical games.",
      "Middlegame/endgame rates compare moves against available legal opportunities, by phase/check/material; motives and soundness are not identified.",
      "Caps are reported as unfinished; all recorded play is assessed plus first-25 and common-completed sensitivities.",
      "Both colors are paired within opening cluster; historical rates and matching strata fixed in bootstrap; intervals describe rollout variability conditional on the reference PGN.",
      "A motif may lack overlap across engines. Strongly caveat 8 opening clusters, tiny referee budget, and no Elo claims."])
    dump(a.output,report)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    modes=p.add_subparsers(dest="command",required=True)
    r=modes.add_parser("run")
    for f in ("assets","stockfish","output"):
        r.add_argument("--"+f,type=Path,required=True)
    r.add_argument("--arm",choices=["foundation","v6_internal","v7_pairs","counterfactual"],required=True)
    r.add_argument("--model",type=Path)
    r.add_argument("--v6-internal",type=Path)
    r.add_argument("--batch",type=int,default=8)
    r.add_argument("--threads",type=int,default=2)
    r.add_argument("--nodes",type=int,default=600)
    r.add_argument("--cap",type=int,default=240)
    r.add_argument("--suffix",default="")
    r.add_argument("--opening",choices=OPENINGS,action="append")
    r.add_argument("--color",choices=["white","black"])
    s=modes.add_parser("summarize")
    s.add_argument("--historical-pgn",type=Path,required=True)
    s.add_argument("--inputs",nargs="+",type=Path,required=True)
    s.add_argument("--output",type=Path,required=True)
    s.add_argument("--min-support",type=int,default=10)
    s.add_argument("--reps",type=int,default=1000)
    s.add_argument("--seed",type=int,default=83)
    a=p.parse_args()
    if a.command=="run":
        if a.arm in {"v6_internal","counterfactual"} and not a.v6_internal:
            p.error("--v6-internal required")
        if a.arm in {"v7_pairs","counterfactual"} and not a.model:
            p.error("--model required")
        if a.batch<1 or a.threads<1 or a.nodes<1 or a.cap<=10:
            p.error("positive batch/threads/nodes and cap>10 required")
        run(a)
    else:
        summarize(a)

if __name__=="__main__":
    main()
