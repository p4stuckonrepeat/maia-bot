"""Isolated experimental Tal opponent: frozen DSC and bounded learned viability readout.

New local games and reproducible standalone arenas only. No FEN input,
online-game integration, network listener, UCI service, or live API.
"""
from __future__ import annotations
import argparse
from collections import defaultdict
import hashlib,json,math
from pathlib import Path
import chess
import chess.pgn
import torch
from research.v6_independent import foundation_loader as foundation
from research.v6_independent import tactical_learning as learn

MODEL_SHA="66b21d7882bb3fb9737bc798e709671325838e5469ed6bfcf114b3abbcb48e24"
CAP=.5
SHORTLIST=4
ARMS=("native","geometry","latent")
def feature_vector(r,arm):
    return torch.cat((r["base"],r["hidden"])) if arm=="latent" else r["base"]

def fit_head(rows,arm):
    rows=[r for r in rows if "viability" in r["targets"]]
    y=torch.tensor([r["targets"]["viability"] for r in rows],dtype=torch.float64)
    if min(int(y.sum()),int((1-y).sum()))<30:raise ValueError("insufficient balanced support")
    x=torch.stack([feature_vector(r,arm) for r in rows]);mu=x.mean(0);sd=x.std(0,unbiased=False).clamp_min(.05)
    x=((x-mu)/sd).clamp(-8,8)
    w=torch.zeros(x.shape[1],dtype=torch.float64,requires_grad=True);c=torch.zeros((),dtype=torch.float64,requires_grad=True)
    wt=torch.where(y>0,.5/y.sum(),.5/(1-y).sum())
    opt=torch.optim.LBFGS([w,c],max_iter=60,line_search_fn="strong_wolfe")
    def closure():
        opt.zero_grad()
        loss=(torch.nn.functional.binary_cross_entropy_with_logits(x@w+c,y,reduction="none")*wt).sum()+.10*w.square().sum()
        loss.backward();return loss
    opt.step(closure)
    return dict(mean=mu.tolist(),scale=sd.tolist(),weight=w.detach().tolist(),bias=float(c.detach()))

def logit(head,x):
    mu,sd,w=[torch.tensor(head[k],dtype=torch.float64) for k in ("mean","scale","weight")]
    if x.shape!=w.shape or mu.shape!=w.shape or sd.shape!=w.shape or not torch.isfinite(w).all() or not (sd>0).all():raise ValueError("readout dimensions")
    v=float(((x-mu)/sd).clamp(-8,8)@w)+head["bias"]
    if not math.isfinite(v):raise ValueError("invalid learned score")
    return v

def corrected(probs, scores):
    """Fixed bounded intervention; never add a move to the native top four."""
    order=sorted(probs,key=lambda u:(-probs[u],u));top=order[:SHORTLIST]
    if set(scores)!=set(top):raise ValueError("shortlist mismatch")
    mass=sum(probs[u] for u in top)
    q={u:probs[u]*math.exp(CAP*math.tanh(scores[u]/2)) for u in top}
    total=sum(q.values())
    if mass<=0 or total<=0:raise ValueError("invalid native mass")
    # Keep every outside-shortlist probability unchanged and preserve top-four mass.
    return {u:(q[u]*mass/total if u in q else v) for u,v in probs.items()}

class ExperimentalOpponent:
    def __init__(self,ref,arm,head=None):
        self.ref,self.arm,self.head=ref,arm,head
    def weights(self,b):
        if b.is_game_over(claim_draw=False):raise ValueError("terminal board")
        p=self.ref.weights(b)
        if self.arm=="native":return p
        top=sorted(p,key=lambda u:(-p[u],u))[:SHORTLIST]
        cache={(b.root().fen(),tuple(u.uci() for u in b.move_stack)):p}
        scores={}
        for u in top:
            move=chess.Move.from_uci(u);child=b.copy(stack=True);child.push(move)
            if child.is_game_over(claim_draw=False):
                # Exact terminal positions are not represented in training.
                # Preserve native distribution for the entire decision.
                return p
            r={"board":b,"move":move}
            base,hidden=learn.features(self.ref,"dsc-150m",r,cache)
            scores[u]=logit(self.head,feature_vector({"base":base,"hidden":hidden},self.arm))
        return corrected(p,scores)
    def __call__(self,b,rng=None):
        w=self.weights(b)
        # Match arena argmax. No external search or stochastic sampling.
        return min(w,key=lambda u:(-w[u],u))

def load(checkpoint_path,arm="native",head_path=None,threads=2,mode="practice",style=False,book=False):
    if arm not in ARMS or mode!="practice" or style or book:raise ValueError("standalone only")
    ref=foundation.load(checkpoint_path,"dsc-150m",threads=threads)
    head=None
    if arm!="native":
        if not head_path:raise ValueError("experimental readout required")
        p=Path(head_path);m=json.loads(p.read_text())
        if m["model_sha256"]!=MODEL_SHA or m["source_commit"]!=learn.SOURCE or m["cap"]!=CAP or m["shortlist"]!=SHORTLIST:raise ValueError("incompatible readout")
        head=m["heads"][arm]
    return ExperimentalOpponent(ref,arm,head)

def train(a):
    rows,manifest=learn.load_rows(a.data)
    ref=foundation.load(a.checkpoint,"dsc-150m")
    cache={}
    for i,r in enumerate(rows):
        r["base"],r["hidden"]=learn.features(ref,"dsc-150m",r,cache)
        if (i+1)%100==0:print("features",i+1,len(rows),flush=True)
    tr=[r for r in rows if learn.hashfold(r["group"])!=0]
    te=[r for r in rows if learn.hashfold(r["group"])==0 and "viability" in r["targets"]]
    heads={arm:fit_head(tr,arm) for arm in ARMS[1:]}
    validation={}
    for arm,head in heads.items():
        validation[arm]=learn.metrics([logit(head,feature_vector(r,arm)) for r in te],[r["targets"]["viability"] for r in te])
    # Within-position preference checks only where viable and refuted options
    # were BOTH independently labeled; this is not full-move accuracy.
    grouped=defaultdict(list)
    for r in te:grouped[learn.fenkey(r["board"])].append(r)
    pairs=[]
    for group in grouped.values():
        for good in group:
            for bad in group:
                if good["targets"]["viability"]==1 and bad["targets"]["viability"]==0:
                    pairs.append((good,bad))
    preferences={}
    for arm in ARMS:
        hits=[]
        for good,bad in pairs:
            # Base features contain log(native probability)/10 at index 13.
            def score(r):
                s=float(r["base"][13])*10
                return s if arm=="native" else s+CAP*math.tanh(logit(heads[arm],feature_vector(r,arm))/2)
            x,y=score(good),score(bad);hits.append(float(x>y)+.5*float(x==y))
        preferences[arm]={"pairs":len(hits),"correct":sum(hits),"rate":sum(hits)/len(hits) if hits else None}
    report={"scope":"experimental standalone only; fixed holdout fold 0",
            "model_sha256":MODEL_SHA,"source_commit":learn.SOURCE,"cap":CAP,"shortlist":SHORTLIST,
            "coverage":manifest,"fit_rows":len(tr),"heldout_rows":len(te),
            "heldout_readouts":validation,"registered_pair_preferences":preferences,
            "limits":["Pairwise diagnostic does not apply the runtime shortlist restriction.",
                      "No final qualification or Elo claim; development exposure remains.",
                      "No training on uncertain labels; compensation head not integrated in this pilot."]}
    a.out.mkdir(parents=True,exist_ok=False)
    (a.out/"training-report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    (a.out/"experimental-readouts.json").write_text(json.dumps({**report,"heads":heads},allow_nan=False)+"\n")
    print(json.dumps(report,indent=2),flush=True)

def practice(a):
    opponent=load(a.checkpoint,a.arm,a.head)
    b=chess.Board();human=a.color=="white"
    print("Local experimental practice. Enter SAN (Nf3) or UCI (g1f3). Type resign to finish.")
    print("Original weights frozen; no connection to external games.")
    while not b.is_game_over(claim_draw=True):
        print("\n"+b.unicode(invert_color=False,orientation=human))
        if b.turn==human:
            try:raw=input("Your move: ").strip()
            except (EOFError,KeyboardInterrupt):raw="resign"
            if raw.lower()=="resign":
                result="0-1" if human else "1-0";reason="resignation";break
            try:
                try:m=b.parse_san(raw)
                except ValueError:m=b.parse_uci(raw)
                if m not in b.legal_moves:raise ValueError("illegal")
            except ValueError:
                print("Illegal move. Try again.");continue
        else:
            m=chess.Move.from_uci(opponent(b));print("Tal:",b.san(m))
        b.push(m)
    else:
        end=b.outcome(claim_draw=True);result=end.result();reason=end.termination.name
    print(b.unicode(orientation=human));print(result,reason)
    if a.pgn:
        g=chess.pgn.Game.from_board(b);g.headers.update(Event="Local Tal experimental practice",White="Human" if human else "Tal DSC experimental",Black="Tal DSC experimental" if human else "Human",Result=result,Termination=reason)
        with a.pgn.open("x") as f:print(g,file=f)

def main():
    q=argparse.ArgumentParser(description=__doc__);sub=q.add_subparsers(dest="command",required=True)
    t=sub.add_parser("train")
    for k in ("data","checkpoint","out"):t.add_argument("--"+k,type=Path,required=True)
    p=sub.add_parser("practice");p.add_argument("--checkpoint",type=Path,required=True);p.add_argument("--head",type=Path);p.add_argument("--arm",choices=ARMS,default="native");p.add_argument("--color",choices=("white","black"),default="white");p.add_argument("--pgn",type=Path)
    a=q.parse_args();{"train":train,"practice":practice}[a.command](a)
if __name__=="__main__":main()
