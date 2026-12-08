"""Historical-only aggression calibration. No serving interface.

Fit conditional empirical motif rates using completed PGNs, with a matched
imitation control. Candidate features are causal; realized trajectories are
used only to weight historical examples, never as prediction inputs.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import random

import chess
import chess.engine
import torch
from torch import nn
import torch.nn.functional as F

from research.unseen_benchmark import read_games, distinct, key, fingerprint, overlap, ranked, side_for, phase
from research.strategic_pilot import material, king_pressure, VALUE
from research.v6_compensation_audit import candidates

NAMES=("check","capture","pressure_growth","quiet_pressure","moved_piece_exposure","coordination_gain","reply_restriction")

def coordinated(b,side):
    k=b.king(not side)
    if k is None:
        return 0
    pieces=set()
    for s in chess.SquareSet(chess.BB_KING_ATTACKS[k]):
        pieces.update(b.attackers(side,s))
    return len(pieces)

def features(b,m,pre,old_pressure,old_coord):
    side=b.turn
    check=b.gives_check(m);capture=b.is_capture(m)
    dest=m.to_square
    b.push(m)
    try:
        # Only captures of the moved piece. Account for the best immediate
        # legal recapture. This remains a shallow proxy, not a soundness claim.
        replies=list(b.legal_moves)
        worst=0.
        for r in replies:
            if not b.is_capture(r):
                continue
            victim_square=r.to_square if not b.is_en_passant(r) else r.to_square+(-8 if b.turn else 8)
            if victim_square!=dest:
                continue
            b.push(r)
            try:
                best=material(b,side)-material(b,not side)
                for rec in b.legal_moves:
                    if rec.to_square==r.to_square and b.is_capture(rec):
                        victim=b.piece_type_at(rec.to_square)
                        best=max(best,material(b,side)-material(b,not side)+VALUE.get(victim,0))
                worst=max(worst,pre-best)
            finally:
                b.pop()
        delta=king_pressure(b,side)-old_pressure
        coord=coordinated(b,side)-old_coord
        return [float(check),float(capture),float(delta>=.10),
                float(not capture and not check and delta>=.10),
                float(worst>=2),float(coord>=1),float(len(replies)<=8)]
    finally:
        b.pop()

def collect(games,ref):
    groups=[]
    for gi,g in enumerate(games):
        b=g.board();side=side_for(g,"Tal");rows=[]
        realized={r["ply"]:r for _,_,r in candidates(g)}
        for ply,m in enumerate(g.mainline_moves()):
            if b.turn==side:
                _,prob=ranked(ref,b)
                legal=sorted(u.uci() for u in b.legal_moves)
                pre=material(b,side)-material(b,not side)
                pressure=king_pressure(b,side);coord=coordinated(b,side)
                f=torch.tensor([features(b,chess.Move.from_uci(u),pre,pressure,coord) for u in legal],dtype=torch.float32)
                # Opportunity-conditioned, exclude forced motif choices from moment matching.
                mask=(f.max(0).values>f.min(0).values)
                context=torch.tensor([float(phase(b)==p) for p in ("opening","middlegame","endgame")]+[
                    float(b.is_check()),max(-1.,min(1.,pre/9.)),min(2.,pressure),
                    min(2.,king_pressure(b,not side)),min(1.,len(legal)/50.)])
                tag=realized.get(ply,{})
                rows.append(dict(f=f,z=torch.tensor([max(prob.get(u,0.),1e-12) for u in legal]).log(),
                    y=legal.index(m.uci()),mask=mask,ctx=context,phase=phase(b),
                    forced=b.is_check(),deficit=bool(tag.get("deficit")),quiet=bool(tag.get("quiet_preparation")),
                    ply=ply,game=gi))
            b.push(m)
        if rows:
            groups.append(rows)
        if (gi+1)%16==0:
            print("cached historical games",gi+1,flush=True)
    return groups

class Calibration(nn.Module):
    def __init__(self):
        super().__init__()
        self.coefficients=nn.Linear(8,len(NAMES))
        nn.init.zeros_(self.coefficients.weight);nn.init.zeros_(self.coefficients.bias)
    def forward(self,r):
        return r["z"]+r["f"]@self.coefficients(r["ctx"]).clamp(-2,2)

def score(model,r):
    return r["z"] if model is None else model(r)

def bucket(r):
    return r["phase"]+("_in_check" if r["forced"] else "_not_in_check")

def moments(model,rows):
    groups=defaultdict(list)
    for r in rows:
        groups[bucket(r)].append(r)
    losses=[]
    for rr in groups.values():
        mask=torch.stack([r["mask"] for r in rr]).float()
        counts=mask.sum(0)
        valid=counts>=1
        if not valid.any():
            continue
        target=torch.stack([r["f"][r["y"]] for r in rr])
        expected=torch.stack([score(model,r).softmax(0)@r["f"] for r in rr])
        gap=((expected-target)*mask).sum(0)/counts.clamp_min(1)
        losses.append((gap[valid].square()*counts[valid]).sum()/counts[valid].sum())
    return torch.stack(losses).mean() if losses else next(model.parameters()).sum()*0

@torch.no_grad()
def metrics(model,groups):
    rows=[r for g in groups for r in g]
    records=defaultdict(lambda:dict(n=0,hits=0,nll=0.,motifs={n:dict(opportunities=0,historical=0.,expected=0.,top1=0.) for n in NAMES}))
    for r in rows:
        z=score(model,r);lp=z.log_softmax(0);idx=int(z.argmax())
        expected=lp.exp()@r["f"]
        names=["all",bucket(r)]
        if r["deficit"]:names.append("realized_sustained_deficit")
        if r["quiet"]:names.append("realized_quiet_preparation")
        for name in names:
            d=records[name];d["n"]+=1;d["hits"]+=int(idx==r["y"]);d["nll"]-=float(lp[r["y"]])
            for i,k in enumerate(NAMES):
                if not r["mask"][i]:continue
                q=d["motifs"][k];q["opportunities"]+=1
                q["historical"]+=float(r["f"][r["y"],i]);q["expected"]+=float(expected[i]);q["top1"]+=float(r["f"][idx,i])
    for d in records.values():
        d["top1"]=d["hits"]/d["n"];d["nll"]/=d["n"]
        for q in d["motifs"].values():
            if q["opportunities"]:
                for k in ("historical","expected","top1"):
                    q[k]/=q["opportunities"]
    sums=counts=0.
    for name,d in records.items():
        if name=="all" or name.startswith("realized_"):continue
        for q in d["motifs"].values():
            n=q["opportunities"];counts+=n;sums+=n*abs(q["historical"]-q["expected"])
    return {"conditional_rate_mae":sums/max(1,counts),"buckets":dict(records)}

def train(tr,dv,w,epochs):
    torch.manual_seed(83);rng=random.Random(83)
    model=Calibration();opt=torch.optim.AdamW(model.parameters(),lr=.004,weight_decay=.1)
    base=metrics(None,dv);best=base
    selected=0;state={k:v.detach().clone() for k,v in model.state_dict().items()}
    def objective(m):
        return m["buckets"]["all"]["nll"]+2*m["conditional_rate_mae"]
    for e in range(1,epochs+1):
        ids=list(range(len(tr)));rng.shuffle(ids)
        for start in range(0,len(ids),8):
            rows=[r for i in ids[start:start+8] for r in tr[i]]
            losses=[]
            for r in rows:
                lp=score(model,r).log_softmax(0)
                ce=-lp[r["y"]];distill=-(r["z"].softmax(0)*lp).sum()
                # Extra emphasis on documented realized trajectory proxies.
                emphasis=1.+(.5 if w>0 and (r["deficit"] or r["quiet"]) else 0.)
                losses.append(emphasis*ce+.1*distill)
            loss=torch.stack(losses).mean()+w*moments(model,rows)
            opt.zero_grad();loss.backward();nn.utils.clip_grad_norm_(model.parameters(),1.);opt.step()
        cur=metrics(model,dv)
        # Predefined noninferiority screen: no >0.5pp top-1 drop or >.01 NLL increase.
        a=cur["buckets"]["all"];b=base["buckets"]["all"]
        eligible=a["top1"]>=b["top1"]-.005 and a["nll"]<=b["nll"]+.01
        print(json.dumps({"weight":w,"epoch":e,"top1":a["top1"],"nll":a["nll"],
                         "conditional_rate_mae":cur["conditional_rate_mae"],"eligible":eligible}),flush=True)
        if eligible and objective(cur)<objective(best):
            selected=e;best=cur;state={k:v.detach().clone() for k,v in model.state_dict().items()}
    return state,{"selected_epoch":selected,"development":best}

def engine_audit(games,ref,models,engine,nodes,stride):
    # Identical positions for every candidate, evaluate all selected moves.
    totals={k:{"positions":0,"loss_low":0.,"loss_high":0.,"both_high_loss":0} for k in models}
    for g in games:
        b=g.board();side=side_for(g,"Tal")
        for ply,m in enumerate(g.mainline_moves()):
            if b.turn==side and b.fullmove_number>15 and ply%(2*stride)==(0 if side else 1):
                _,prob=ranked(ref,b);legal=sorted(u.uci() for u in b.legal_moves)
                pre=material(b,side)-material(b,not side);p=king_pressure(b,side);c=coordinated(b,side)
                r=dict(f=torch.tensor([features(b,chess.Move.from_uci(u),pre,p,c) for u in legal],dtype=torch.float32),
                    z=torch.tensor([max(prob.get(u,0.),1e-12) for u in legal]).log(),
                    ctx=torch.tensor([float(phase(b)==k) for k in ("opening","middlegame","endgame")]+[
                    float(b.is_check()),max(-1.,min(1.,pre/9.)),min(2.,p),min(2.,king_pressure(b,not side)),min(1.,len(legal)/50.)]))
                with torch.no_grad():
                    chosen={k:legal[int(score(v,r).argmax())] for k,v in models.items()}
                losses=[]
                for budget in (nodes,4*nodes):
                    limit=chess.engine.Limit(nodes=budget)
                    best=engine.analyse(b,limit)["score"].pov(side).score(mate_score=10000)
                    scores={u:engine.analyse(b,limit,root_moves=[chess.Move.from_uci(u)])["score"].pov(side).score(mate_score=10000)
                            for u in sorted(set(chosen.values()))}
                    losses.append({k:max(0,best-scores[u]) for k,u in chosen.items()})
                for k,d in totals.items():
                    lo,hi=losses[0][k],losses[1][k];d["positions"]+=1
                    d["loss_low"]+=lo;d["loss_high"]+=hi;d["both_high_loss"]+=int(min(lo,hi)>=150)
            b.push(m)
    for d in totals.values():
        if d["positions"]:
            d["loss_low"]/=d["positions"];d["loss_high"]/=d["positions"]
    return totals

def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ("assets","train-pgn","dev-pgn","screen-pgn","prior-pgn","output"):
        a.add_argument("--"+n,type=Path,required=True)
    a.add_argument("--stockfish",required=True)
    a.add_argument("--epochs",type=int,default=5)
    a.add_argument("--nodes",type=int,default=2000)
    args=a.parse_args()
    tr=list(distinct(read_games(args.train_pgn)));dv=list(distinct(read_games(args.dev_pgn)))
    sc=list(distinct(read_games(args.screen_pgn)));prior=list(distinct(read_games(args.prior_pgn)))
    if not tr or not dv or not sc or overlap([key(g) for g in tr],[key(g) for g in dv]) or overlap([key(g) for g in prior+tr+dv],[key(g) for g in sc]):
        raise ValueError("nonempty game-disjoint datasets required")
    if len(prior)!=256 or len(tr)!=192 or len(dv)!=32 or len(sc)!=32 or [key(g) for g in prior[:224]]!=[key(g) for g in tr+dv]:
        raise ValueError("unexpected historical split")
    from server import FrozenPolicy
    ref=FrozenPolicy(args.assets,2)
    tg=collect(tr,ref);dg=collect(dv,ref)
    args.output.mkdir(parents=True,exist_ok=False)
    report={"train_fingerprint":fingerprint([key(g) for g in tr]),"dev_fingerprint":fingerprint([key(g) for g in dv]),
        "screen_fingerprint":fingerprint([key(g) for g in sc]),"excluded_fingerprint":fingerprint([key(g) for g in prior]),
        "baseline_development":metrics(None,dg),"candidates":{},
        "limitations":["Motif rates measure proxies only, not verified intent or sacrifice soundness.",
        "The new screen is disjoint from 256 previously sampled games; foundation pretraining overlap unknown.",
        "Historical teacher-forced predictions are not standalone gameplay. No release or live integration."]}
    models={"foundation":None}
    for w in (0.,1.,4.):
        state,result=train(tg,dg,w,args.epochs)
        name=f"weight_{w}";report["candidates"][name]=result
        model=Calibration();model.load_state_dict(state);model.eval();models[name]=model
        torch.save({"state":state,"weight":w,"names":NAMES,"train_fingerprint":report["train_fingerprint"]},args.output/(name+".pt"))
    # Select once on development before opening the new screen.
    def objective(k):
        m=report["candidates"][k]["development"]
        return m["buckets"]["all"]["nll"]+2*m["conditional_rate_mae"]
    chosen=min(report["candidates"],key=objective)
    report["development_selected"]=chosen
    (args.output/"development.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    sg=collect(sc,ref)
    compare={"foundation":None,"imitation_control":models["weight_0.0"],"development_selected":models[chosen]}
    report["screen"]={k:metrics(v,sg) for k,v in compare.items()}
    with chess.engine.SimpleEngine.popen_uci(args.stockfish) as e:
        e.configure({"Threads":1,"Hash":64})
        report["screen_engine_audit"]=engine_audit(sc,ref,compare,e,args.nodes,6)
    (args.output/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps({"development_selected":chosen,"screen":{k:{"top1":m["buckets"]["all"]["top1"],"nll":m["buckets"]["all"]["nll"],"conditional_rate_mae":m["conditional_rate_mae"],"motifs":m["buckets"]["all"]["motifs"]} for k,m in report["screen"].items()},"screen_engine_audit":report["screen_engine_audit"]},indent=2),flush=True)

if __name__=="__main__":
    main()
