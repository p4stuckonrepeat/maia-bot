"""Fit-only, same-position comparisons with per-defense verification budgets."""
import chess
import chess.engine
import torch

from research.strategic_pilot import king_pressure, material

class VerifiedPreferences:
    """Coach metadata never enters the expert at inference."""
    def __init__(self,path):
        self.engine=chess.engine.SimpleEngine.popen_uci(str(path))
        self.engine.configure({"Threads":1,"Hash":16})
    def __enter__(self):return self
    def __exit__(self,*args):self.engine.quit()

    def candidates(self,r):
        z=r["z"]; f=r["f"]; a=r["action"]; y=r["y"]
        order=torch.argsort(z,descending=True,stable=True).tolist()
        alt_q=[i for i in order if a[i,7] and i!=y and z[i]>=z[y]-2.5]
        alt_a=[i for i in order if (f[i,0] or f[i,2] or f[i,5]) and i!=y and z[i]>=z[y]-2.5]
        eligible=bool(a[y,7] or f[y,0] or f[y,2] or f[y,5] or f[y,4])
        return list(dict.fromkeys([y]+alt_q[:1]+alt_a[:1])) if eligible else []

    def pool(self,b,side):
        self.engine.configure({"Clear Hash":None})
        q=self.engine.analyse(b,chess.engine.Limit(nodes=6000),multipv=min(3,b.legal_moves.count()))
        return [e["pv"][0] for e in q if e.get("pv")]

    def inspect(self,b,m):
        side=b.turn
        value=lambda q:material(q,side)-material(q,not side)
        initial=value(b)
        pressure=king_pressure(b,side)
        after=b.copy(stack=True); after.push(m)
        immediate=king_pressure(after,side)-pressure
        if after.outcome(claim_draw=False):return None
        defenses=self.pool(after,side)
        if len(defenses)<2:return None
        replies=[]
        for reply in defenses:
            game=after.copy(stack=True); game.push(reply)
            score=[]; longest=None
            for n in (1800,7200):
                self.engine.configure({"Clear Hash":None})
                end=game.outcome(claim_draw=False)
                if end:
                    score.append(0 if end.winner is None else 1500 if end.winner==side else -1500)
                    longest=[]
                else:
                    res=self.engine.analyse(game,chess.engine.Limit(nodes=n))
                    score.append(res["score"].pov(side).score(mate_score=1500))
                    longest=res.get("pv",[])
            mat=[value(game)-initial]; p=[king_pressure(game,side)-pressure]
            for u in longest[:3]:
                if u not in game.legal_moves:raise ValueError("invalid verified defense line")
                game.push(u);mat.append(value(game)-initial);p.append(king_pressure(game,side)-pressure)
            replies.append((tuple(score),mat,p,reply.uci()))
        worst=[min(x[0][i] for x in replies) for i in range(2)]
        near=[x for x in replies if all(x[0][i]-worst[i]<=45 for i in range(2))]
        near_high=[x for x in replies if x[0][1]-worst[1]<=45]
        risk=bool(near_high) and any(len(x[1])>=3 and max(x[1][0],x[1][2])<=-2 for x in near_high)
        delay=len(near)>=2 and all(len(x[2])==4 and min(x[2][2:])>=max(0.,immediate)+.10 for x in near)
        return {"score":worst,"verified_replies":len(replies),"stable_near":len(near),
                "risk":risk,"delay":bool(delay),"immediate":immediate,
                "best_agrees":min(replies,key=lambda x:(x[0][0],x[3]))[3]==min(replies,key=lambda x:(x[0][1],x[3]))[3]}

    def coach(self,b,legal,r,broad=False):
        if not r["player"] or r["phase"]!="middlegame" or r["forced"]:return [],{}
        choices=self.candidates(r); y=r["y"]
        if len(choices)<2:return [],{}
        seq={i:self.inspect(b,chess.Move.from_uci(legal[i])) for i in choices}
        seq={i:x for i,x in seq.items() if x is not None}
        if len(seq)<2 or y not in seq:return [],seq
        best=[max(x["score"][k] for x in seq.values()) for k in range(2)]
        pairs=[]; categories={}
        for i,x in seq.items():
            lost=[best[k]-x["score"][k] for k in range(2)]
            x["regret"]=lost
            x["exposure"]=bool(r["f"][i,4]) or x["risk"]
            x["quiet"]=bool(r["action"][i,7])
        yb=seq[y]
        for i,x in seq.items():
            if i==y or abs(float(r["z"][i]-r["z"][y]))>2.5:continue
            if max(yb["regret"])<=45 and x["exposure"] and min(x["regret"])>=100:
                pairs.append((y,i,1.));categories[i]="avoid_costly_exposure"
            elif (max(yb["regret"])<=35 and max(x["regret"])<=50 and yb["quiet"]!=x["quiet"]
                  and ((yb["risk"] and not x["exposure"]) or (yb["quiet"] and yb["delay"] and not x["delay"]))):
                pairs.append((y,i,.6));categories[i]="supported_preparation_or_compensation"
            elif broad and max(yb["regret"])<=45 and min(x["regret"])>=90 and yb["quiet"]!=x["quiet"]:
                ix=i if yb["quiet"] else y
                attack=seq[ix]["immediate"]>=.10 or bool(r["f"][ix,0]) or bool(r["f"][ix,5])
                if attack and x["best_agrees"] and yb["best_agrees"]:
                    pairs.append((y,i,.7))
                    categories[i]="verified_declined_attack" if yb["quiet"] else "verified_attack_over_quiet"
        return pairs,{"choices":seq,"labels":categories}
