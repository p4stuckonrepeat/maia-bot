"""Standalone offline rollout extension: twelve fixed, matched opening families."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import chess
import chess.engine
import chess.pgn
import torch

from research import v7_counterfactual_rollouts as base
from research.unseen_benchmark import ranked

ORIGINAL = dict(base.OPENINGS)
ADDITIONAL = {
    "scandinavian_qa5": "e4 d5 exd5 Qxd5 Nc3 Qa5 d4 Nf6 Nf3 c6",
    "pirc_austrian": "e4 d6 d4 Nf6 Nc3 g6 f4 Bg7 Nf3 O-O",
    "slav_mainline": "d4 d5 c4 c6 Nf3 Nf6 Nc3 dxc4 a4 Bf5",
    "dutch_leningrad": "d4 f5 g3 Nf6 Bg2 g6 Nf3 Bg7 O-O O-O",
}
OPENINGS={**ORIGINAL, **ADDITIONAL}

def fixtures(openings):
    base.OPENINGS = OPENINGS
    return [base.Fixture(o,side) for o in openings for side in chess.COLORS]

def expert(a):
    from chessds_dsc.predictor import PositionInput
    from research.v7_preference_expert import PreferenceExpert
    from research.v7_preference_features import preference_row
    from server import FrozenPolicy

    ref=FrozenPolicy(a.assets,a.threads)
    policy=PreferenceExpert.load(a.model)
    items=fixtures(a.opening or OPENINGS)
    results=[]
    a.output.mkdir(parents=True,exist_ok=True)
    name="preference_expert"
    with chess.engine.SimpleEngine.popen_uci(str(a.stockfish)) as engine, (a.output/(name+".pgn")).open("x") as f:
        engine.configure({"Threads":1,"Hash":32})
        engine_name=engine.id["name"]
        while items:
            pending=[]
            for g in items:
                outcome=g.board.outcome(claim_draw=True)
                if not outcome and g.board.ply()<a.cap and g.board.turn!=g.side:
                    g.push(engine.play(g.board,chess.engine.Limit(nodes=a.nodes),game=object()).move)
                    outcome=g.board.outcome(claim_draw=True)
                if outcome or g.board.ply()>=a.cap:
                    r=g.finish(name,outcome,f)
                    r["changed_from_native_150m"]=getattr(g,"changed_from_native",0)
                    results.append(r)
                    print(name,r["opening"],r["color"],r["result"],r["reason"],r["plies"],flush=True)
                else:
                    pending.append(g)
            for i in range(0,len(pending),a.batch):
                batch=pending[i:i+a.batch]
                predictions=ref.model.predict_batch([PositionInput(g.board) for g in batch])
                for g,pred in zip(batch,predictions,strict=True):
                    legal,row=preference_row(g.board,g.side,g.states)
                    _,p=ranked(ref,g.board,pred)
                    if set(p)!=set(legal):
                        raise ValueError("policy/board legal mask mismatch")
                    row["z"]=torch.tensor([max(p[u],1e-12) for u in legal]).log()
                    row["player"]=True
                    with torch.no_grad():
                        score=policy(row)
                    if score.shape!=row["z"].shape or not torch.isfinite(score).all():
                        raise ValueError("expert returned invalid legal logits")
                    idx=int(score.argmax())
                    if idx!=int(row["z"].argmax()):
                        g.changed_from_native=getattr(g,"changed_from_native",0)+1
                    # preference_row extends causal_row; the inherited
                    # f/mask/phase fields are the same seven-motif audit.
                    g.observe(row,idx)
                    g.push(chess.Move.from_uci(legal[idx]))
            items=pending
    # The inherited statistics helper reserves 'counterfactual' as the
    # generic challenger role and computes the paired-v6 interval for it.
    base.dump(a.output/(name+".json"),dict(arm="counterfactual",policy_name=name,
        games=results,engine=engine_name,engine_sha256=base.digest(a.stockfish),
        nodes=a.nodes,cap=a.cap,batch=a.batch,threads=a.threads,
        config_sha256=base.digest(a.assets/"dsc-150m-v1.json"),
        weights_sha256=base.digest(a.assets/"dsc-150m-v1.safetensors"),
        model_sha256=base.digest(a.model),adapter_sha256=None))

def verified_scores(path,pgn):
    expected={(x["opening"],x["color"]):x for x in json.loads(path.read_text())["games"]}
    actual={}
    with pgn.open() as f:
        while g:=chess.pgn.read_game(f):
            if g.errors:
                raise ValueError(str(g.errors))
            key=g.headers["Event"].split(": ",1)[1], "white" if g.headers["White"].startswith("Tal research") else "black"
            if key in actual or key not in expected:
                raise ValueError(f"unmatched fixture: {key}")
            r=expected[key]
            b=g.board()
            moves=[]
            for m in g.mainline_moves():
                if m not in b.legal_moves:
                    raise ValueError(f"illegal move for {key}")
                b.push(m)
                moves.append(m.uci())
            end=b.outcome(claim_draw=True)
            result=end.result() if end else "*"
            if (r["plies"]!=len(moves) or r["prefix"]!=moves[:len(r["prefix"])]
                    or r["result"]!=result or g.headers["Result"]!=result
                    or r["reason"]!=(end.termination.name if end else "cap_unfinished")):
                raise ValueError(f"invalid PGN result or settings: {key}")
            actual[key]=moves
    if actual.keys()!=expected.keys():
        raise ValueError("missing game scores")
    return actual

def summary(a):
    arms=("foundation","v6_internal","v7_pairs")
    previous=[a.previous_control/(n+".json") for n in arms]
    added=[a.new_control/(n+".json") for n in arms]
    expert_json=a.expert/"preference_expert.json"
    exp=json.loads(expert_json.read_text())
    if exp.get("policy_name")!="preference_expert":
        raise ValueError("expected Expert arm, not earlier counterfactual fit")
    expected_groups=[set(ORIGINAL)]*len(arms)+[set(ADDITIONAL)]*len(arms)+[set(OPENINGS)]
    inputs=[*previous,*added,expert_json]
    scores={}
    for path, groups in zip(inputs,expected_groups,strict=True):
        arm=path.stem
        result=verified_scores(path,path.with_suffix(".pgn"))
        if result.keys()!={(o,c) for o in groups for c in ("white","black")}:
            raise ValueError("fixed opening and color plan not followed")
        all_scores=scores.setdefault(arm,{})
        if all_scores.keys() & result.keys():
            raise ValueError("overlapping fixture shards")
        all_scores.update(result)
    # Stats helper checks pinned settings and model consistency per arm.
    tmp=a.output.with_suffix(".raw.json")
    base.summarize(SimpleNamespace(inputs=inputs,historical_pgn=a.historical_pgn,output=tmp,
        min_support=a.min_support,reps=a.reps,seed=a.seed))
    result=json.loads(tmp.read_text())
    for k in ("outcomes","games","arm_model_hashes"):
        result[k]["preference_expert"]=result[k].pop("counterfactual")
    for field in ("style_all_recorded","style_first_25_policy_turns","style_common_completed"):
        for motif in result[field].values():
            motif["arms"]["preference_expert"]=motif["arms"].pop("counterfactual")
    result["verified_scores"]=sum(len(g) for g in scores.values())
    result["expert_changed_from_native_on_own_trajectory"]=sum(
        g.get("changed_from_native_150m",0) for g in result["games"]["preference_expert"])
    result["additional_only_outcomes"]={}
    for arm,games in result["games"].items():
        sub=[g for g in games if g["opening"] in ADDITIONAL]
        w=sum(g["result"]==("1-0" if g["color"]=="white" else "0-1") for g in sub)
        d=sum(g["result"]=="1/2-1/2" for g in sub)
        c=sum(g["result"]=="*" for g in sub)
        result["additional_only_outcomes"][arm]=dict(win=w,draw=d,loss=len(sub)-w-d-c,capped=c)
    result["additional_families"]=list(ADDITIONAL)
    result["exact_trajectory_counts"]={a:{b:sum(line==q[key] for key,line in p.items())
        for b,q in scores.items() if b!=a} for a,p in scores.items()}
    result["exact_trajectory_counts_additional_only"]={a:{b:sum(line==q[key] for key,line in p.items()
        if key[0] in ADDITIONAL) for b,q in scores.items() if b!=a} for a,p in scores.items()}
    result["limits"]=[x.replace("8 opening clusters","12 opening clusters") for x in result["limits"]]
    result["limits"]+=["Controls on the first eight starts are reused exact phase-3 scores; four added starts are new.",
        "The Expert ran without search for its own moves. Stockfish served solely as the matched opponent."]
    base.dump(a.output,result)
    tmp.unlink()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    modes=p.add_subparsers(dest="command",required=True)
    run=modes.add_parser("run")
    for f in ("assets","stockfish","output"):
        run.add_argument("--"+f,type=Path,required=True)
    run.add_argument("--arm",choices=["foundation","v6_internal","v7_pairs","preference_expert"],required=True)
    run.add_argument("--model",type=Path)
    run.add_argument("--v6-internal",type=Path)
    run.add_argument("--opening",choices=OPENINGS,action="append")
    run.add_argument("--batch",type=int,default=8)
    run.add_argument("--threads",type=int,default=2)
    run.add_argument("--nodes",type=int,default=600)
    run.add_argument("--cap",type=int,default=240)
    s=modes.add_parser("summarize")
    for f in ("previous-control","new-control","expert","historical-pgn","output"):
        s.add_argument("--"+f,type=Path,required=True)
    s.add_argument("--min-support",type=int,default=10)
    s.add_argument("--reps",type=int,default=1000)
    s.add_argument("--seed",type=int,default=83)
    modes.add_parser("fixtures")
    a=p.parse_args()
    if a.command=="fixtures":
        print(json.dumps({o:next(g.prefix for g in fixtures([o])) for o in OPENINGS},indent=2))
    elif a.command=="summarize":
        summary(a)
    elif a.arm=="preference_expert":
        if not a.model:
            p.error("--model required for Expert")
        expert(a)
    else:
        if a.arm=="v6_internal" and not a.v6_internal:
            p.error("--v6-internal required")
        if a.arm=="v7_pairs" and not a.model:
            p.error("--model required for v7_pairs")
        base.OPENINGS=OPENINGS
        base.run(SimpleNamespace(**{**vars(a),"opening":a.opening or list(ADDITIONAL),"suffix":"","color":None}))

if __name__=="__main__":
    main()
