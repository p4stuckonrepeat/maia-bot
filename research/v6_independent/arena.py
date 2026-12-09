"""Offline-only local chess arena with fixed opening pairs and replayable PGNs."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import hashlib
from importlib import import_module
import json
from pathlib import Path
import random

import chess
import chess.engine
import chess.pgn


OPENINGS={
    "sicilian_najdorf":"e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6",
    "ruy_lopez_closed":"e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7",
    "french_advance":"e4 e6 d4 d5 e5 c5 c3 Nc6 Nf3 Qb6",
    "queens_gambit_declined":"d4 d5 c4 e6 Nc3 Nf6 Bg5 Be7 e3 O-O",
    "kings_indian_classical":"d4 Nf6 c4 g6 Nc3 Bg7 e4 d6 Nf3 O-O",
    "scandinavian_qa5":"e4 d5 exd5 Qxd5 Nc3 Qa5 d4 Nf6 Nf3 c6",
}
COUNTS=("turns","check","capture","quiet_ring_growth","king_ring_growth","later_turns")
PROTOCOL="tal-v6-independent-arena-v1"


def sha(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def write(path,data):
    with path.open("x") as f:
        json.dump(data,f,indent=2,allow_nan=False)
        f.write("\n")

def fixture(opening):
    b=chess.Board()
    for san in OPENINGS[opening].split():b.push_san(san)
    return b,tuple(m.uci() for m in b.move_stack)

def ring(b,actor):
    k=b.king(not actor)
    return sum(bool(b.attackers_mask(actor,s)) for s in chess.scan_forward(chess.BB_KING_ATTACKS[k])) if k is not None else 0

def as_legal(b,move):
    if isinstance(move,str):move=chess.Move.from_uci(move)
    if not isinstance(move,chess.Move) or move not in b.legal_moves:
        raise ValueError(f"offline policy returned illegal move: {move}")
    return move

@dataclass
class State:
    opening:str
    side:bool
    board:chess.Board
    prefix:tuple
    stats:list=field(default_factory=lambda:[0]*len(COUNTS))

    def observe(self,move):
        check=self.board.gives_check(move);cap=self.board.is_capture(move)
        before=ring(self.board,self.side)
        later=self.board.ply()>=30
        self.board.push(move)
        after=ring(self.board,self.side)
        for i,v in enumerate((True,check,cap,later and not (check or cap or move.promotion) and after>before,
               later and after>before,later)):self.stats[i]+=int(v)

    @property
    def color(self):return "white" if self.side else "black"

    def finish(self,outcome,name,opponent):
        r=outcome.result() if outcome else "*"
        reason=outcome.termination.name if outcome else "cap_unfinished"
        g=chess.pgn.Game.from_board(self.board)
        g.headers.update(Event=f"Offline v6 arena: {self.opening}", White=name if self.side else opponent,
            Black=opponent if self.side else name,Result=r,Termination=reason)
        info=dict(opening=self.opening,color=self.color,plies=self.board.ply(),start=list(self.prefix),
            result=r,reason=reason,policy_counts=dict(zip(COUNTS,self.stats,strict=True)),
            uci_sha256=hashlib.sha256(" ".join(m.uci() for m in self.board.move_stack).encode()).hexdigest())
        return g,info

def decision_seed(seed,state):
    token=json.dumps([seed,state.opening,state.color,state.stats[0]],separators=(",",":")).encode()
    return int.from_bytes(hashlib.sha256(token).digest()[:8],"big")

def choose_batch(policy, pending, policy_seed=None, decode_greedy=False):
    boards=[s.board.copy(stack=True) for s in pending]
    if decode_greedy:
        choices=[]
        for board in boards:
            weights=policy.weights(board)
            if set(weights)!={m.uci() for m in board.legal_moves} or max(weights.values())<=0:
                raise ValueError("greedy control requires full legal aligned practice scores")
            choices.append(min(weights,key=lambda u:(-weights[u],u)))
        return choices
    if policy_seed is not None:
        return [policy(b,rng=random.Random(decision_seed(policy_seed,s)))
                for b,s in zip(boards,pending,strict=True)]
    if hasattr(policy,"pick_many"):
        return list(policy.pick_many(boards))
    return [policy(b) for b in boards]

def play(policy,engine,openings,name,opponent,nodes,cap,stream,on_finish=None,policy_seed=None,decode_greedy=False):
    """Same start/colors and 1-thread, fresh-engine TT after each referee ply."""
    pending=[State(name_,side,*fixture(name_)) for name_ in openings for side in chess.COLORS]
    report=[]
    while pending:
        turns=[]
        for s in pending:
            b=s.board
            outcome=b.outcome(claim_draw=True)
            if not outcome and b.ply()<cap and b.turn!=s.side:
                m=engine.play(b,chess.engine.Limit(nodes=nodes),game=object()).move
                b.push(as_legal(b,m))
                outcome=b.outcome(claim_draw=True)
            if outcome or b.ply()>=cap:
                g,record=s.finish(outcome,name,opponent)
                print(g,file=stream,end="\n\n",flush=True)
                report.append(record)
                if on_finish:on_finish(record)
            else:
                turns.append(s)
        if turns:
            picks=choose_batch(policy,turns,policy_seed,decode_greedy)
            for s,m in zip(turns,picks,strict=True):
                s.observe(as_legal(s.board,m))
        pending=turns
    return report

def locator(value):
    mod,sep,attr=value.partition(":")
    if not sep or not mod or not attr:raise ValueError("factory must be module:callable")
    fn=getattr(import_module(mod),attr)
    if not callable(fn):raise ValueError("factory is not callable")
    return fn

def do_run(a):
    config=json.loads(a.factory_config)
    if not isinstance(config,dict):raise ValueError("--factory-config must encode object")
    expected=a.checkpoint_sha256
    if expected:
        p=Path(config.get("checkpoint_path",""))
        if not p.is_file() or sha(p)!=expected:
            raise ValueError("local checkpoint does not match pinned SHA256")
    fn=locator(a.factory)
    policy=fn(**config)
    if not callable(policy) and not hasattr(policy,"pick_many"):raise ValueError("factory returned no policy")
    if a.decode_greedy and (config.get("mode")!="practice" or not hasattr(policy,"weights")):
        raise ValueError("--decode-greedy requires practice mode with legal weights")
    source_path=getattr(import_module(fn.__module__),"__file__",None)
    source_hash=sha(Path(source_path)) if source_path else None
    a.output.mkdir(parents=True,exist_ok=False)
    pp=a.output/"games.pgn"
    with chess.engine.SimpleEngine.popen_uci(str(a.stockfish)) as e, pp.open("x") as f:
        e.configure({"Threads":1,"Hash":32})
        opp=e.id["name"]
        print("arena ready",a.label,len(a.opening or OPENINGS)*2,opp,flush=True)
        rows=play(policy,e,a.opening or OPENINGS,a.label,opp,a.nodes,a.cap,f,
            lambda r:print(a.label,r["opening"],r["color"],r["result"],r["reason"],r["plies"],flush=True),a.policy_seed,a.decode_greedy)
    report=dict(protocol=PROTOCOL,policy=a.label,factory=a.factory,checkpoint_sha256=expected,
        factory_source_sha256=source_hash,
        policy_settings={k:config[k] for k in ("threads","mode","strength","style","book") if k in config},
        policy_seed=a.policy_seed,decode_mode="argmax_practice_weights" if a.decode_greedy else "native",opponent=opp,opponent_sha256=sha(a.stockfish),
        nodes=a.nodes,cap=a.cap,opponent_threads=1,hash_mib=32,
        pgn_sha256=sha(pp),games=rows,
        notes=["Only local isolated boards. No server, site, network service, or arbitrary live game input.",
               "Stockfish is only the referee/opponent; node count has no Elo interpretation.",
               "A fresh UCI game object resets the referee each decision; allowed claimable draws end immediately."])
    write(a.output/"games.json",report)
    verify(a.output)

def verify(directory):
    p=directory/"games.pgn";r=json.loads((directory/"games.json").read_text())
    if r["protocol"]!=PROTOCOL or sha(p)!=r["pgn_sha256"]:raise ValueError("wrong protocol or PGN hash")
    planned={(x["opening"],x["color"]):x for x in r["games"]}
    if len(planned)!=len(r["games"]):raise ValueError("duplicate fixture manifest")
    found=set()
    with p.open() as f:
        while g:=chess.pgn.read_game(f):
            if g.errors:raise ValueError("malformed PGN")
            o=g.headers["Event"].split(": ",1)[1]
            white=g.headers["White"]==r["policy"]
            if g.headers["White" if not white else "Black"]!=r["opponent"] or g.headers["White" if white else "Black"]!=r["policy"]:
                raise ValueError("PGN policy or opponent mismatch")
            k=o,"white" if white else "black"
            if k not in planned or k in found:raise ValueError("unexpected fixture")
            x=planned[k];found.add(k)
            b=g.board();moves=list(g.mainline_moves())
            us=tuple(m.uci() for m in moves)
            start=fixture(o)[1]
            check=State(o,white,chess.Board(),start)
            for i,m in enumerate(moves):
                as_legal(check.board,m)
                if i>=len(start) and check.board.turn==white:check.observe(m)
                else:check.board.push(m)
            end=check.board.outcome(claim_draw=True)
            reason=end.termination.name if end else "cap_unfinished"
            if (us[:len(start)]!=start or tuple(x["start"])!=start or len(us)!=x["plies"] or len(us)>r["cap"] or
                (not end and len(us)!=r["cap"]) or x["result"]!=g.headers["Result"] or
                x["result"]!=(end.result() if end else "*") or x["reason"]!=g.headers["Termination"] or
                x["reason"]!=reason or hashlib.sha256(" ".join(us).encode()).hexdigest()!=x["uci_sha256"] or
                dict(zip(COUNTS,check.stats))!=x["policy_counts"]):
                raise ValueError(f"inconsistent replay for {k}")
    if found!=planned.keys():raise ValueError("missing fixture")
    return r,planned

def point(record):
    r=record["result"]
    return None if r=="*" else .5 if r=="1/2-1/2" else float((r=="1-0")== (record["color"]=="white"))

def outcome(rows):
    x=[point(r) for r in rows.values()]
    n=len(x);k=x.count(None);s=sum(a for a in x if a is not None)
    return dict(games=n,wins=x.count(1),draws=x.count(.5),losses=x.count(0),capped=k,
        game_score_bounds=[s/n,(s+k)/n],complete_game_score=s/(n-k) if n>k else None)

def percentile(vals,q):
    vals=sorted(vals)
    k=(len(vals)-1)*q
    i=int(k);f=k-i
    return vals[i]*(1-f)+vals[min(len(vals)-1,i+1)]*f

def compare(a):
    r,origin=verify(a.reference); t,other=verify(a.challenger)
    pinned=("opponent_sha256","cap","opponent_threads","hash_mib","policy_seed")
    if any(r[k]!=t[k] for k in pinned):
        raise ValueError("different pinned referee/fixtures")
    if a.compare_node_budgets:
        same=("policy","checkpoint_sha256","factory_source_sha256","policy_settings")
        if r["nodes"]==t["nodes"] or any(r[k]!=t[k] for k in same):
            raise ValueError("node anchors must differ only in budget, not policy")
        common=origin.keys()&other.keys()
        if not common:raise ValueError("no shared fixtures")
        origin={k:origin[k] for k in common}; other={k:other[k] for k in common}
    elif r["nodes"]!=t["nodes"] or origin.keys()!=other.keys():
        raise ValueError("policy comparison requires identical referee budget and fixtures")
    openings=sorted({o for o,_ in origin})
    if any((o,c) not in origin for o in openings for c in ("white","black")):
        raise ValueError("opening pairs must include both colors")
    paired_completed=[o for o in openings if all(point(arm[o,c]) is not None
        for arm in (origin,other) for c in ("white","black"))]
    deltas=[sum(point(other[o,c])-point(origin[o,c]) for c in ("white","black"))/2
        for o in paired_completed]
    rng=random.Random(a.seed)
    draws=[sum(rng.choices(deltas,k=len(deltas)))/len(deltas) for _ in range(a.reps)] if len(deltas)>=4 else []
    ref,alt=outcome(origin),outcome(other)
    result=dict(reference=r["policy"],challenger=t["policy"],reference_hash=r["checkpoint_sha256"],
        challenger_hash=t["checkpoint_sha256"],opening_pairs=len(openings),reference_nodes=r["nodes"],challenger_nodes=t["nodes"],
        exact_full_trajectory_matches=sum(x["uci_sha256"]==other[k]["uci_sha256"] for k,x in origin.items()),
        fully_completed_pairs=len(paired_completed),reference_results=ref,challenger_results=alt,
        score_delta_bounds=[alt["game_score_bounds"][0]-ref["game_score_bounds"][1],
                            alt["game_score_bounds"][1]-ref["game_score_bounds"][0]],
        complete_pair_delta=sum(deltas)/len(deltas) if deltas else None,
        complete_pair_95ci=[percentile(draws,.025),percentile(draws,.975)] if draws else None,
        bootstrap_seed=a.seed,bootstrap_reps=a.reps,
        notes=["Bootstrap clusters are openings with both colors held together; descriptive with only six families.",
               "Fully completed subsets exclude caps; bounds over all fixtures treat a capped result as unknown.",
               "Results are tied to this pinned computational opponent, not Chess.com/Lichess/over-the-board Elo."])
    write(a.output,result)
    print(json.dumps(result,indent=2))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    q=p.add_subparsers(dest="command",required=True)
    r=q.add_parser("run")
    r.add_argument("--factory",required=True);r.add_argument("--factory-config",default="{}")
    r.add_argument("--label",required=True);r.add_argument("--checkpoint-sha256");r.add_argument("--policy-seed",type=int);r.add_argument("--decode-greedy",action="store_true")
    for x in ("stockfish","output"):r.add_argument("--"+x,type=Path,required=True)
    r.add_argument("--opening",choices=OPENINGS,action="append")
    r.add_argument("--nodes",type=int,default=600);r.add_argument("--cap",type=int,default=200)
    v=q.add_parser("verify");v.add_argument("--input",type=Path,required=True)
    c=q.add_parser("compare")
    for x in ("reference","challenger","output"):c.add_argument("--"+x,type=Path,required=True)
    c.add_argument("--reps",type=int,default=2000);c.add_argument("--seed",type=int,default=6083)
    c.add_argument("--compare-node-budgets",action="store_true",help="contrast two budgets on the exact shared starts under the same policy")
    q.add_parser("fixtures")
    a=p.parse_args()
    if a.command=="run":
        if a.cap<=10 or a.nodes<1 or (a.opening and len(set(a.opening))!=len(a.opening)):
            p.error("positive nodes, cap>10, and distinct openings required")
        if a.factory.startswith("research.v6_independent.") is False:
            p.error("load a declared independent offline policy factory")
        do_run(a)
    elif a.command=="verify":
        _,planned=verify(a.input)
        print(f"verified {len(planned)} offline games")
    elif a.command=="compare":compare(a)
    else:print(json.dumps({o:fixture(o)[1] for o in OPENINGS},indent=2))

if __name__=="__main__":
    main()
