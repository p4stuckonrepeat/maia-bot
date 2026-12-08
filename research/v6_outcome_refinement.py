"""Offline research only: matched outcome supervision with Tal historical anchors.

No engine, service, network, or live-game integration. A successful pilot is
not a release. Preserve the published v6 research adapter and frozen model.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

SEED = 620851
V6_SHA = "9115e11b58b89772cfade96b4a86444ee541c64c81fe804a0b248db5217b8774"
CAP = .6
MARGIN = 2 * CAP
ACTIONS = 8192  # accommodates native promotion indices beyond the 64x64 board


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def validate_path(path):
    if any("reserve" in p.casefold() for p in Path(path).resolve().parts):
        raise ValueError("reserve must not be mounted or read")
    return Path(path)


def advantage(a, b, minimum=4):
    """Only matched completed branches count; unfinished is never a draw."""
    if len(a) != len(b):
        raise ValueError("unmatched replicates")
    valid = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    if any(x not in (0., .5, 1.) or y not in (0., .5, 1.) for x, y in valid):
        raise ValueError("invalid result")
    delta = [x-y for x, y in valid]
    # Require positive advantage and more favorable than unfavorable pairs.
    mean = sum(delta)/len(delta) if delta else None
    good = len(delta) >= minimum and mean >= .25 and sum(d>0 for d in delta)>sum(d<0 for d in delta)
    return dict(pairs=len(delta), mean=mean, positive=good)


class Residual(nn.Module):
    """Low-rank research probe on frozen native activations, not a feature bonus."""
    def __init__(self, width, rank=8):
        super().__init__()
        self.context = nn.Linear(width, rank, bias=False)
        self.action = nn.Embedding(ACTIONS, rank)
        nn.init.zeros_(self.action.weight)

    def forward(self, row):
        h = row["h"].float().mean(0)
        ids = row["idx"].long()
        if ids.min() < 0 or ids.max() >= ACTIONS:
            raise ValueError("native action ID out of range")
        base = row["base"].float()
        # A move outside the certified near-tie set cannot be promoted.
        eligible = base >= base.max() - MARGIN
        raw = self.action(ids) @ self.context(F.layer_norm(h, h.shape))
        delta = CAP * torch.tanh(raw / CAP)
        return base + torch.where(eligible, delta, torch.zeros_like(delta))


def loss_for(model, row):
    base = row["base"].float()
    z = model(row)
    target = row["y"]
    lp, prior = z.log_softmax(0), base.log_softmax(0)
    ce = -lp[target]
    kl = (prior.exp() * (prior-lp)).sum()
    evidence = row.get("evidence", {})
    if evidence.get("positive") and target != int(base.argmax()):
        # Only positively supported disagreements receive outcome gradients.
        pair = F.softplus(z[int(base.argmax())] - z[target])
        return ce + .5 * kl + .75 * pair
    # Distill the existing policy elsewhere; do not train on an unsupported
    # disagreement merely because it was historically played.
    return kl + (0.25 * ce if target == int(base.argmax()) else 0.)


def fit(rows, seed=SEED, epochs=8):
    if not rows or not any(r.get("evidence", {}).get("positive") for r in rows):
        raise ValueError("insufficient outcome evidence")
    torch.manual_seed(seed)
    model = Residual(rows[0]["h"].shape[-1])
    opt = torch.optim.AdamW(model.parameters(), lr=.002, weight_decay=.05)
    rng = random.Random(seed)
    for _ in range(epochs):
        order = list(range(len(rows)))
        rng.shuffle(order)
        for start in range(0, len(order), 16):
            batch = order[start:start+16]
            opt.zero_grad()
            torch.stack([loss_for(model, rows[i]) for i in batch]).mean().backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.)
            opt.step()
    return model.eval()


@torch.no_grad()
def metrics(rows, model=None):
    if not rows:
        raise ValueError("empty score set")
    exact = nll = changed = 0
    supporting = preference = 0
    for r in rows:
        base = r["base"]
        z = base if model is None else model(r)
        p = int(z.argmax())
        exact += p == r["y"]
        changed += p != int(base.argmax())
        nll -= float(z.log_softmax(0)[r["y"]])
        if r.get("evidence", {}).get("positive"):
            supporting += 1
            preference += p == r["y"]
    return dict(n=len(rows), exact=int(exact), nll=nll/len(rows),
                changed=int(changed), supported_positions=supporting,
                supported_tal_picks=int(preference))


def read_anchors(path, limit, seed):
    import chess.pgn
    items = []
    with path.open() as f:
        while g := chess.pgn.read_game(f):
            if g.errors or g.headers["Result"] not in ("1-0", "0-1", "1/2-1/2"):
                raise ValueError("malformed or unfinished historical record")
            names = [g.headers[k].split(",")[0].strip().lower() for k in ("White", "Black")]
            if names.count("tal") != 1:
                raise ValueError("ambiguous Tal side")
            side = names[0] == "tal"
            moves = tuple(m.uci() for m in g.mainline_moves())
            gid = hashlib.sha256(" ".join(moves).encode()).hexdigest()
            items.append((gid, g, side, moves[:12]))
    if len({x[0] for x in items}) != len(items):
        raise ValueError("duplicate historical games")
    random.Random(seed).shuffle(items)
    for gid, g, side, prefix in items[:limit]:
        board = g.board()
        candidates = []
        for m in g.mainline_moves():
            if board.turn == side and 24 <= board.ply() <= 80 and board.legal_moves.count() >= 3:
                candidates.append((gid, board.ply(), board.copy(stack=True), m.uci(), prefix))
            board.push(m)
        if candidates:
            yield random.Random(f"{seed}:{gid}").choice(candidates)


def rollout(ref, board, tal_move, base_move, replicates, cap, batch, seed):
    """Pair two forced root choices, then play both sides with frozen v6.
    Common random numbers by replicate and continuation ply; no search."""
    import chess
    from chessds_dsc import PositionInput
    from research.unseen_benchmark import ranked
    side = board.turn
    branches = []
    for i in range(replicates):
        for name, u in (("tal", tal_move), ("base", base_move)):
            b = board.copy(stack=True)
            b.push_uci(u)
            branches.append(dict(i=i, arm=name, board=b, moves=[u], score=None, reason=None))
    active = branches[:]
    while active:
        waiting = []
        for x in active:
            b = x["board"]
            end = b.outcome(claim_draw=True)
            if end is not None:
                x["score"] = .5 if end.winner is None else float(end.winner == side)
                x["reason"] = end.termination.name
            elif b.ply() >= cap:
                x["reason"] = "cap_unfinished"
            else:
                waiting.append(x)
        for start in range(0, len(waiting), batch):
            group = waiting[start:start+batch]
            preds = ref.model.predict_batch([PositionInput(x["board"]) for x in group])
            for x, pred in zip(group, preds, strict=True):
                b = x["board"]
                _, p = ranked(ref, b, pred)
                legal = sorted(m.uci() for m in b.legal_moves)
                if set(p) != set(legal):
                    raise ValueError("policy legal map mismatch")
                prob = np.asarray([max(float(p[m]), 1e-12) for m in legal]) ** (1/.7)
                prob /= prob.sum()
                # Same random variate across paired branches at each ply.
                u = random.Random(f"{seed}:{x['i']}:{b.ply()}").random()
                pick = min(int(np.searchsorted(np.cumsum(prob), u, side="right")), len(legal)-1)
                move = legal[pick]
                b.push(chess.Move.from_uci(move))
                x["moves"].append(move)
        active = waiting
    record = [{k:v for k,v in x.items() if k != "board"} for x in branches]
    a = [x["score"] for x in record if x["arm"] == "tal"]
    b = [x["score"] for x in record if x["arm"] == "base"]
    return advantage(a,b), record


def verify_rollout(root, records, cap):
    for record in records:
        b = root.copy(stack=True)
        for u in record["moves"]:
            if b.outcome(claim_draw=True) or b.ply() >= cap:
                raise ValueError("record continues beyond termination")
            b.push_uci(u)
        end = b.outcome(claim_draw=True)
        reason = end.termination.name if end else "cap_unfinished"
        score = None if end is None else .5 if end.winner is None else float(end.winner == root.turn)
        if record["reason"] != reason or record["score"] != score or (end is None and b.ply() != cap):
            raise ValueError("recorded outcome does not match replay")
        if record["reason"] == "cap_unfinished" and record["score"] is not None:
            raise ValueError("capped game counted as completed")


def run(a):
    from server import FrozenPolicy
    from research.v7_causal_benchmark import load_v6_adapter
    from research.v7_final_sequence import extract
    from safetensors.torch import save_file
    a.out.mkdir(parents=True, exist_ok=False)
    if sha(a.v6) != V6_SHA:
        raise ValueError("wrong v6 research adapter")
    manifest = json.loads(validate_path(a.data/"manifest.json").read_text())
    paths = {p: validate_path(a.data/(p+".pgn")) for p in ("train","dev")}
    for p, path in paths.items():
        if sha(path) != manifest["parts"][p]["pgn_sha256"]:
            raise ValueError("historical corpus fingerprint mismatch")
    anchors = {p:list(read_anchors(path, a.games, SEED+(p=="dev"))) for p,path in paths.items()}
    train = anchors["train"]
    ids = {x[0] for x in train}
    prefixes = {x[4] for x in train}
    fens = {" ".join(x[2].fen().split()[:4]) for x in train}
    anchors["dev"] = [x for x in anchors["dev"] if x[0] not in ids and x[4] not in prefixes
                      and " ".join(x[2].fen().split()[:4]) not in fens]
    if not train or not anchors["dev"]:
        raise ValueError("no disjoint historical anchors")
    ref = FrozenPolicy(a.assets, a.threads)
    load_v6_adapter(ref, a.v6)
    ref.model.model.requires_grad_(False)
    rows = {p:extract(ref.model, [[x] for x in part], a.batch) for p,part in anchors.items()}
    # Independently confirm that the extracted native logits and official
    # policy probabilities describe exactly the same reference.
    from chessds_dsc import PositionInput
    from research.unseen_benchmark import ranked
    for p, rr in rows.items():
        for start in range(0,len(rr),a.batch):
            mini = anchors[p][start:start+a.batch]
            predictions = ref.model.predict_batch([PositionInput(x[2]) for x in mini])
            for row, x, pred in zip(rr[start:start+a.batch],mini,predictions,strict=True):
                _, probs = ranked(ref,x[2],pred)
                if set(probs) != set(row["moves"]):
                    raise ValueError("native reference legal support mismatch")
                expected = torch.tensor([probs[m] for m in row["moves"]])
                if not torch.allclose(row["base"].softmax(0),expected,atol=2e-6,rtol=2e-5):
                    raise ValueError("native reference distribution mismatch")
    with (a.out/"rollouts.jsonl").open("x", buffering=1) as log:
        for p, rr in rows.items():
            for r, x in zip(rr, anchors[p], strict=True):
                z, y = r["base"], r["y"]
                best = int(z.argmax())
                if (y != best and y in z.topk(min(3,len(z))).indices.tolist()
                        and float(z[best]-z[y]) <= MARGIN):
                    ev, records = rollout(ref, x[2], r["moves"][y], r["moves"][best],
                                          a.replicates, a.cap, a.batch, f"{SEED}:{x[0]}")
                    # Replay each branch independently before accepting labels.
                    verify_rollout(x[2], records, a.cap)
                    r["evidence"] = ev
                    print(p, x[0][:12], ev, flush=True)
                    log.write(json.dumps(dict(partition=p, game=x[0], root_fen=x[2].fen(),
                        root_history=[m.uci() for m in x[2].move_stack], evidence=ev,
                        branches=records), allow_nan=False)+"\n")
    support = sum(bool(r.get("evidence",{}).get("positive")) for r in rows["train"])
    report = dict(v6_sha256=V6_SHA, input_sha256={p:sha(path) for p,path in paths.items()},
                  rollout_sha256=sha(a.out/"rollouts.jsonl"), seed=SEED,
                  replicates=a.replicates, cap=a.cap, baseline={p:metrics(rr) for p,rr in rows.items()},
                  status="insufficient_support", release_eligible=False)
    if support >= 4:
        model = fit(rows["train"])
        report["candidate"] = {p:metrics(rr,model) for p,rr in rows.items()}
        path = a.out/"pilot.safetensors"
        save_file({k:v.detach().contiguous() for k,v in model.state_dict().items()},str(path),
                  metadata={"v6_sha256":V6_SHA,"status":"offline research only"})
        report["checkpoint_sha256"] = sha(path)
        report["status"] = "exploratory_pilot_not_validated"
    report["limitations"] = ["Outcome labels depend on frozen native-policy self-play, not objective move correctness.",
        "Development anchors are not a fresh final test. No Elo estimate or playing strength improvement is established.",
        "A separate opening-disjoint standalone tournament with both colors and multiple independent opponents is required.",
        "Historical likelihood, post-opening move agreement, attack continuity, restraint, and sacrifice compensation must independently pass non-regression checks.",
        "No reserve, Stockfish, service, or live API was used."]
    (a.out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps(report,indent=2),flush=True)


def smoke():
    assert not advantage([1.,1.,None,1.],[0.,0.,0.,0.])["positive"]
    assert advantage([1.,1.,.5,1.],[0.,0.,.5,0.])["positive"]
    assert not advantage([0.,0.,.5,0.],[1.,1.,.5,1.])["positive"]
    torch.manual_seed(7)
    r = dict(h=torch.randn(8,16), idx=torch.tensor([10,11,12]), base=torch.tensor([0.,-.1,-2.]), y=1,
             evidence={"positive":True})
    m = Residual(16)
    assert torch.equal(m(r),r["base"])
    fitted = fit([r]*16)
    assert float((fitted(r)-r["base"]).abs().max()) <= CAP+1e-6
    assert fitted(r)[2] == r["base"][2]
    assert torch.isfinite(loss_for(fitted,r))
    unsupported = dict(r, evidence={"positive":False})
    zero = Residual(16)
    assert abs(float(loss_for(zero,unsupported))) < 1e-6
    from tempfile import TemporaryDirectory
    from safetensors.torch import save_file, load_file
    with TemporaryDirectory() as d:
        path = str(Path(d)/"test.safetensors")
        save_file({k:v.detach().contiguous() for k,v in fitted.state_dict().items()},path)
        restored = Residual(16)
        restored.load_state_dict(load_file(path),strict=True)
        assert torch.equal(restored(r),fitted(r))
    print("synthetic controls passed; no actual chess evaluation")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--smoke", action="store_true")
    for n in ("data","assets","v6","out"):
        p.add_argument("--"+n,type=Path)
    p.add_argument("--games",type=int,default=16)
    p.add_argument("--replicates",type=int,default=4)
    p.add_argument("--cap",type=int,default=240)
    p.add_argument("--batch",type=int,default=8)
    p.add_argument("--threads",type=int,default=2)
    a=p.parse_args()
    if a.smoke:
        smoke()
    else:
        if any(getattr(a,n) is None for n in ("data","assets","v6","out")):
            p.error("data, assets, v6 and out required")
        if not (4<=a.replicates<=16 and 4<=a.games<=256 and 120<=a.cap<=360 and 1<=a.batch<=32 and 1<=a.threads<=4):
            p.error("invalid experiment budget")
        run(a)
