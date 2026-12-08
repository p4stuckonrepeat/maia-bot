"""Offline author-annotation supervision on researcher-authorized completed games.

Keep Tal-authored labels separate from coauthor/editor/engine labels.
Missing labels are unknown, not negatives. No source prose is stored.
"""
import argparse
import hashlib
import json
from pathlib import Path
import random

import chess
import torch
from torch import nn
import torch.nn.functional as F

from research.unseen_benchmark import read_games, distinct, key, fingerprint, overlap, ranked, side_for
from research.strategic_pilot import history, move_features
from research.v6_style import Style, concepts, era, objective
from research.v6_annotations import LABELS, game_id

NAMES=tuple(sorted(LABELS))

def load_records(path,games):
    archive={game_id(g):g for g in games}
    records=json.loads(path.read_text())
    if not isinstance(records,list) or not records:
        raise ValueError("nonempty structured annotation array required")
    out={}
    for r in records:
        for field in ("source","locator","permission","annotator"):
            if not isinstance(r.get(field),str) or not r[field].strip():
                raise ValueError(f"missing provenance: {field}")
        if r["annotator"]!="Mikhail Tal":
            raise ValueError("this pilot accepts individually attributed Tal labels only")
        if r.get("attribution")!="tal_only":
            raise ValueError("mixed or uncertain attribution is not allowed in this pilot")
        g=archive.get(r["game_sha256"])
        if g is None:
            raise ValueError("annotation game not present in assigned split")
        ply=r["ply"]
        moves=list(g.mainline_moves())
        if type(ply) is not int or not 0<=ply<len(moves):
            raise ValueError("invalid ply")
        b=g.board()
        for m in moves[:ply]:
            b.push(m)
        if b.turn!=side_for(g,"Tal") or r["move"]!=moves[ply].uci():
            raise ValueError("annotation not aligned with historical Tal move")
        positive=r.get("labels",[]);negative=r.get("negative_labels",[])
        if not isinstance(positive,list) or not isinstance(negative,list):
            raise ValueError("concept lists required")
        p,n=set(positive),set(negative)
        if not p or not (p|n)<=LABELS or p&n:
            raise ValueError("invalid or contradictory concept labels")
        ident=(r["game_sha256"],ply)
        if ident in out:
            raise ValueError("duplicate annotation")
        out[ident]=(p,n)
    return out

def collect(games,records,ref):
    groups=[]
    for g in games:
        gid=game_id(g);b=g.board();rows=[]
        for ply,m in enumerate(g.mainline_moves()):
            if (gid,ply) in records:
                _,probs=ranked(ref,b)
                legal=sorted(u.uci() for u in b.legal_moves)
                ctx=history(b,b.turn,16)
                c=[concepts(b,chess.Move.from_uci(u)) for u in legal]
                x=torch.tensor([move_features(b,u,ctx)+v for u,v in zip(legal,c)],dtype=torch.float32)
                z=torch.tensor([max(probs.get(u,0.),1e-12) for u in legal]).log()
                y=legal.index(m.uci())
                positive,negative=records[gid,ply]
                target=torch.tensor([float(n in positive) for n in NAMES])
                mask=torch.tensor([n in positive or n in negative for n in NAMES])
                rows.append(((x,z,y,torch.tensor(c),{},era(g),"annotated","unknown"),target,mask))
            b.push(m)
        if rows:
            groups.append(rows)
    return groups

class AnnotatedStyle(Style):
    def __init__(self,width):
        super().__init__(width,False)
        self.author_concept=nn.Linear(48,len(NAMES))
    def forward(self,row):
        x,z,*_=row
        h=self.hidden(torch.cat([x,x.new_zeros(len(x),8)],dim=-1))
        return z+self.policy(h).squeeze(-1),self.concept(h)
    def author_logits(self,row):
        x=row[0]
        return self.author_concept(self.hidden(torch.cat([x,x.new_zeros(len(x),8)],dim=-1)))

@torch.no_grad()
def metrics(model,groups):
    n=hits=known=correct=0
    nll=author_loss=0.
    by_label={name:{"positive":0,"negative":0,"correct":0} for name in NAMES}
    for group in groups:
        for row,y,mask in group:
            logits=row[1] if model is None else model(row)[0]
            idx=row[2]
            hits+=int(int(logits.argmax())==idx)
            n+=1;nll-=float(logits.log_softmax(0)[idx])
            if model is not None:
                a=model.author_logits(row)[idx]
                pred=a>=0
                author_loss+=float(F.binary_cross_entropy_with_logits(a[mask],y[mask],reduction="sum"))
                known+=int(mask.sum());correct+=int((pred[mask]==y[mask].bool()).sum())
                for i,name in enumerate(NAMES):
                    if mask[i]:
                        by_label[name]["positive" if y[i] else "negative"]+=1
                        by_label[name]["correct"]+=int(pred[i]==bool(y[i]))
    return {"positions":n,"top1":hits/n,"policy_nll":nll/n,"known_labels":known,
            "author_label_accuracy":correct/known if known else None,
            "author_label_nll":author_loss/known if known else None,
            "label_coverage":by_label if model is not None else None}

def train(groups,dev,weight,epochs):
    torch.manual_seed(83);rng=random.Random(83)
    model=AnnotatedStyle(groups[0][0][0][0].shape[1])
    opt=torch.optim.AdamW(model.parameters(),lr=3e-4,weight_decay=.05)
    best=metrics(model,dev);state={k:v.detach().clone() for k,v in model.state_dict().items()};selected=0
    def score(m):
        return m["policy_nll"]+weight*m["author_label_nll"]
    for epoch in range(1,epochs+1):
        ids=list(range(len(groups)));rng.shuffle(ids)
        for i in ids:
            losses=[]
            for row,y,mask in groups[i]:
                a=model.author_logits(row)[row[2]]
                losses.append(objective(model,row,"contrastive")+weight*F.binary_cross_entropy_with_logits(a[mask],y[mask]))
            opt.zero_grad();torch.stack(losses).mean().backward()
            nn.utils.clip_grad_norm_(model.parameters(),1.);opt.step()
        cur=metrics(model,dev)
        if score(cur)<score(best):
            best=cur;state={k:v.detach().clone() for k,v in model.state_dict().items()};selected=epoch
    return state,{"selected_epoch":selected,"metrics":best}

def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ("assets","train-pgn","dev-pgn","train-labels","dev-labels","output"):
        a.add_argument("--"+n,type=Path,required=True)
    a.add_argument("--epochs",type=int,default=5)
    args=a.parse_args()
    if not 1<=args.epochs<=20:
        a.error("invalid epochs")
    tr=list(distinct(read_games(args.train_pgn)));dv=list(distinct(read_games(args.dev_pgn)))
    if not tr or not dv or overlap([key(g) for g in tr],[key(g) for g in dv]):
        raise ValueError("nonempty game-disjoint annotation corpora required")
    train_records=load_records(args.train_labels,tr);dev_records=load_records(args.dev_labels,dv)
    if len(train_records)<30 or len(dev_records)<10:
        raise ValueError("pilot requires at least 30 train and 10 development annotations")
    if len({k[0] for k in train_records})<5 or len({k[0] for k in dev_records})<3:
        raise ValueError("pilot requires annotated positions across at least 5 train and 3 dev games")
    from server import FrozenPolicy
    ref=FrozenPolicy(args.assets,2)
    tg=collect(tr,train_records,ref);dg=collect(dv,dev_records,ref)
    args.output.mkdir(parents=True,exist_ok=False)
    report={"baseline":metrics(None,dg),"labels":list(NAMES),"train_games":len(tg),"dev_games":len(dg),
            "train_fingerprint":fingerprint([key(g) for g in tr]),"dev_fingerprint":fingerprint([key(g) for g in dv]),
            "train_labels_sha256":hashlib.sha256(args.train_labels.read_bytes()).hexdigest(),
            "dev_labels_sha256":hashlib.sha256(args.dev_labels.read_bytes()).hexdigest(),"candidates":{},
            "note":"Authorization and attribution statements must be independently verified. Positive-only labels cannot establish specificity. Development is not independent final validation."}
    for label,weight in (("matched_control",0.),("author_supervised",.3)):
        state,result=train(tg,dg,weight,args.epochs)
        report["candidates"][label]=result
        torch.save({"state":state,"labels":list(NAMES),"weight":weight},args.output/(label+".pt"))
        (args.output/"development.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,indent=2,allow_nan=False),flush=True)
if __name__=="__main__":
    main()
