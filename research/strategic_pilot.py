"""Experimental offline residual policy for completed historical games.

Frozen DSC probabilities are the reference; this is NOT internal transformer
fine-tuning. Candidate is selected on development data only, never on a reserve.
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

from research.unseen_benchmark import read_games, distinct, key, fingerprint, overlap, ranked, side_for, phase

VALUE={chess.PAWN:1,chess.KNIGHT:3,chess.BISHOP:3,chess.ROOK:5,chess.QUEEN:9,chess.KING:0}

def material(b,c):
    return sum(v*len(b.pieces(p,c)) for p,v in VALUE.items())

def king_pressure(b,c):
    king=b.king(not c)
    if king is None:
        return 0.
    zone=chess.SquareSet(chess.BB_KING_ATTACKS[king]) | chess.SquareSet.from_square(king)
    return sum(len(b.attackers(c,s)) for s in zone)/20.

def mobility(b,c):
    # Pseudo-mobility proxy, not a count of legal moves for the other side.
    return sum(len(b.attacks(s) & ~chess.SquareSet(b.occupied_co[c])) for s in chess.SquareSet(b.occupied_co[c]))/100.

def structure(b,c):
    pawns=b.pieces(chess.PAWN,c)
    files=[len(pawns & chess.SquareSet(chess.BB_FILES[i])) for i in range(8)]
    doubled=sum(max(0,n-1) for n in files)
    isolated=sum(n for i,n in enumerate(files) if not (i>0 and files[i-1]) and not (i<7 and files[i+1]))
    return [doubled/8.,isolated/8.]

def snapshot(b,c):
    return [(material(b,c)-material(b,not c))/20.,king_pressure(b,c),king_pressure(b,not c),mobility(b,c),mobility(b,not c),*structure(b,c),*structure(b,not c)]

def history(b,c,window):
    past=b.copy(stack=True)
    records=[]
    for _ in range(window):
        if not past.move_stack:
            break
        past.pop()
        records.append(snapshot(past,c))
    current=snapshot(b,c)
    avg=[sum(r[i] for r in records)/len(records) if records else current[i] for i in range(len(current))]
    return current+avg+[x-y for x,y in zip(current,avg)]+[len(records)/window]

def move_features(b,u,context):
    m=chess.Move.from_uci(u)
    c=b.turn
    mover=b.piece_type_at(m.from_square)
    victim=chess.PAWN if b.is_en_passant(m) else b.piece_type_at(m.to_square)
    prior=snapshot(b,c)
    check=b.gives_check(m)
    castling=b.is_castling(m)
    b.push(m)
    try:
        after=snapshot(b,c)
        attacked=b.is_attacked_by(not c,m.to_square)
        defended=b.is_attacked_by(c,m.to_square)
        enemy_king=b.king(not c)
        distance=chess.square_distance(m.to_square,enemy_king) if enemy_king is not None else 7
        return context+[VALUE.get(mover,0)/9.,VALUE.get(victim,0)/9.,float(check),float(castling),float(bool(m.promotion)),float(attacked),float(defended),distance/7.,*after,*[a-p for a,p in zip(after,prior)]]
    finally:
        b.pop()

class Residual(nn.Module):
    def __init__(self,width,hidden=48):
        super().__init__()
        self.net=nn.Sequential(nn.Linear(width,hidden),nn.Tanh(),nn.Linear(hidden,1,bias=False))
        nn.init.zeros_(self.net[-1].weight)

    def forward(self,features,base):
        return base+self.net(features).squeeze(-1)

def cache(games,policy,player,window):
    groups=[]
    for g in games:
        c=side_for(g,player)
        board=g.board()
        rows=[]
        for ply,move in enumerate(g.mainline_moves()):
            if board.turn==c:
                order,probs=ranked(policy,board)
                legal=sorted(m.uci() for m in board.legal_moves)
                context=history(board,c,window)
                x=torch.tensor([move_features(board,u,context) for u in legal],dtype=torch.float32)
                # Retain exact legal support of the reference; a tiny floor avoids log(0).
                z=torch.tensor([max(probs.get(u,0.),1e-12) for u in legal]).log()
                rows.append((x,z,legal.index(move.uci()),phase(board),ply))
            board.push(move)
        if rows:
            groups.append(rows)
    return groups

def scores(model,rows,sequence_weight=0.):
    sizes=[len(r[1]) for r in rows]
    if model is None:
        pred=[r[1] for r in rows]
    else:
        pred=model(torch.cat([r[0] for r in rows]),torch.cat([r[1] for r in rows])).split(sizes)
    ce=[]
    hits=[]
    confidence=[]
    for logits,(_,_,target,_,_) in zip(pred,rows):
        ce.append(-F.log_softmax(logits,dim=0)[target])
        hits.append(int(int(logits.argmax())==target))
        mask=torch.arange(len(logits))!=target
        margin=logits[target]-logits[mask].max() if mask.any() else logits.new_tensor(20.)
        confidence.append(torch.sigmoid(margin))
    penalty=[]
    stats={}
    for n in (3,5):
        windows=matches=0
        for i in range(len(rows)-n+1):
            segment=rows[i:i+n]
            if any(r[3]=="opening" for r in segment) or any(b[4]!=a[4]+2 for a,b in zip(segment,segment[1:])):
                continue
            windows+=1
            matches+=int(all(hits[i:i+n]))
            penalty.append(1-torch.stack(confidence[i:i+n]).prod())
        stats[str(n)]=[matches,windows]
    loss=torch.stack(ce).mean()
    objective=loss+(sequence_weight*torch.stack(penalty).mean() if penalty else 0.)
    return objective,hits,float(loss.detach()),stats

@torch.no_grad()
def metrics(model,groups):
    hits=count=0
    nll=0.
    seq={"3":[0,0],"5":[0,0]}
    per_game=[]
    for rows in groups:
        _,h,l,s=scores(model,rows)
        hits+=sum(h)
        count+=len(h)
        nll+=l*len(h)
        per_game.append({"hits":sum(h),"positions":len(h)})
        for n in seq:
            seq[n]=[a+b for a,b in zip(seq[n],s[n])]
    return {"top1":hits/count,"nll":nll/count,"positions":count,"sequences":{n:{"matches":a,"windows":b,"rate":a/b if b else None} for n,(a,b) in seq.items()},"per_game":per_game}

def paired_ci(a,b,seed=91):
    rng=random.Random(seed)
    paired=list(zip(a["per_game"],b["per_game"]))
    ds=[]
    for _ in range(1000):
        s=rng.choices(paired,k=len(paired))
        ds.append(sum(x["hits"]-y["hits"] for x,y in s)/sum(y["positions"] for _,y in s))
    ds.sort()
    return [ds[25],ds[975]]

def train(train_groups,dev_groups,weight,epochs,seed):
    torch.manual_seed(seed)
    model=Residual(train_groups[0][0][0].shape[1])
    opt=torch.optim.AdamW(model.parameters(),lr=3e-4,weight_decay=.02)
    rng=random.Random(seed)
    baseline=metrics(None,dev_groups)
    best=baseline
    best_state={k:v.detach().clone() for k,v in model.state_dict().items()}
    selected=0
    for epoch in range(1,epochs+1):
        ids=list(range(len(train_groups)))
        rng.shuffle(ids)
        for i in ids:
            opt.zero_grad()
            loss,*_=scores(model,train_groups[i],weight)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(),1.)
            opt.step()
        candidate=metrics(model,dev_groups)
        # Prefer better imitation; NLL breaks ties. The frozen policy can win.
        if (candidate["top1"],-candidate["nll"])>(best["top1"],-best["nll"]):
            best=candidate
            best_state={k:v.detach().clone() for k,v in model.state_dict().items()}
            selected=epoch
    return best_state,{"baseline":baseline,"candidate":best,"selected_epoch":selected,"paired_top1_delta_95ci":paired_ci(best,baseline)}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--assets",type=Path,required=True)
    p.add_argument("--train-pgn",type=Path,required=True)
    p.add_argument("--dev-pgn",type=Path,required=True)
    p.add_argument("--player",default="Tal")
    p.add_argument("--windows",nargs="+",type=int,default=[8,16,32,64])
    p.add_argument("--epochs",type=int,default=5)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if any(w not in (8,16,32,64) for w in a.windows) or a.epochs<1:
        p.error("invalid history window or epoch count")
    tr=list(distinct(read_games(a.train_pgn)))
    dev=list(distinct(read_games(a.dev_pgn)))
    if not tr or not dev or overlap([key(g) for g in tr],[key(g) for g in dev]):
        raise ValueError("nonempty disjoint train and development games required")
    from server import FrozenPolicy
    policy=FrozenPolicy(a.assets,2)
    a.output.mkdir(parents=True,exist_ok=False)
    report={"train_games":len(tr),"dev_games":len(dev),"train_fingerprint":fingerprint([key(g) for g in tr]),"dev_fingerprint":fingerprint([key(g) for g in dev]),"foundation":"frozen DSC-150M v1","candidates":{},"note":"Exploratory development results, not final test. No production changes."}
    for window in a.windows:
        tg=cache(tr,policy,a.player,window)
        dg=cache(dev,policy,a.player,window)
        for weight in (0.,.25):
            name=f"history{window}_seq{weight}"
            state,result=train(tg,dg,weight,a.epochs,83)
            report["candidates"][name]=result
            torch.save({"state":state,"window":window,"sequence_weight":weight,"train_fingerprint":report["train_fingerprint"],"dev_fingerprint":report["dev_fingerprint"]},a.output/(name+".pt"))
            (a.output/"development.json").write_text(json.dumps(report,indent=2,allow_nan=False))
if __name__=="__main__":
    main()
