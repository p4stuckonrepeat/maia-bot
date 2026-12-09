"""Offline Tal v6 tactical-supervision experiment.

Uses completed PGNs only. Exact mating certificates provide counterfactual
labels, never centipawn scores or an external engine. The v6 reference is
frozen. No service, live board integration, or runtime search is changed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random

import chess
import torch
from torch import nn
from torch.nn import functional as F

SEEDS = (6209, 6211)
CAP = 3.0
V6_SHA = "9115e11b58b89772cfade96b4a86444ee541c64c81fe804a0b248db5217b8774"


def mate_one(board):
    """Return all legal mate-in-one witnesses; no static material heuristic."""
    wins = []
    for move in list(board.generate_legal_moves()):
        if not board.gives_check(move):
            continue
        board.push(move)
        try:
            if board.is_checkmate():
                wins.append(move.uci())
        finally:
            board.pop()
    return sorted(wins)


def forced_mate_two(board, move):
    """Certificate: every legal defense has a mating answer.
    A quiet first move is allowed; None is inconclusive, not a bad move.
    """
    if move not in board.legal_moves:
        return None
    b = board.copy(stack=True)
    b.push(move)
    replies = list(b.legal_moves)
    if not replies or b.is_game_over(claim_draw=True):
        return None
    proof = {}
    for reply in replies:
        b.push(reply)
        try:
            if b.is_game_over(claim_draw=True):
                return None
            wins = mate_one(b)
            if not wins:
                return None
            proof[reply.uci()] = wins[0]
        finally:
            b.pop()
    return proof


def checking_mate_two(board, move):
    if move not in board.legal_moves or not board.gives_check(move):
        return None
    return forced_mate_two(board, move)


def tactical_labels(board):
    """Only proven short mating facts. No assumption that material is value."""
    labels = {}
    for move in sorted(board.legal_moves, key=lambda m: m.uci()):
        b = board.copy(stack=True)
        b.push(move)
        immediate = b.is_checkmate()
        # A claimable draw does not prevent an opponent from choosing mate.
        refutation = [] if b.is_game_over(claim_draw=False) else mate_one(b)
        proof = None if immediate or refutation else forced_mate_two(board, move)
        checking = board.gives_check(move)
        labels[move.uci()] = dict(mate_now=immediate, opponent_mates=refutation,
                                  checking_mate_two=proof if checking else None,
                                  quiet_mate_two=proof if not checking else None)
    return labels


def read_anchors(path, maximum, per_game):
    from research.unseen_benchmark import read_games, key, side_for
    if any("reserve" in p.casefold() for p in path.resolve().parts):
        raise ValueError("sealed reserve is not an input")
    games = list(read_games(path))
    if len({key(g) for g in games}) != len(games):
        raise ValueError("duplicate games")
    games = sorted(games, key=lambda g: hashlib.sha256(
        " ".join(key(g)).encode()).hexdigest())[:maximum]
    result = []
    for g in games:
        gid = hashlib.sha256(" ".join(key(g)).encode()).hexdigest()
        prefix = key(g)[:12]
        side = side_for(g, "Tal")
        b = g.board()
        anchors = []
        for m in g.mainline_moves():
            if b.turn == side and b.ply() >= 24 and b.legal_moves.count() >= 2:
                anchors.append((gid, b.ply(), b.copy(stack=True), m.uci(), prefix))
            b.push(m)
        rng = random.Random("v6-tactics:" + gid)
        rng.shuffle(anchors)
        result.extend(anchors[:per_game])
    return result


class TacticalResidual(nn.Module):
    """Learn a bounded correction to native logits, not a search-based picker."""
    def __init__(self, width, action_count, rank=32):
        super().__init__()
        if action_count < 1:
            raise ValueError("positive native policy width required")
        self.context = nn.Sequential(nn.LayerNorm(width),
                                     nn.Linear(width, rank), nn.Tanh())
        self.action = nn.Embedding(action_count, rank)
        nn.init.zeros_(self.action.weight)

    def forward(self, row):
        h = row["h"].float().mean(0)
        idx = row["idx"].long()
        if int(idx.min()) < 0 or int(idx.max()) >= self.action.num_embeddings:
            raise ValueError("native action ID out of range")
        d = self.action(idx) @ self.context(h)
        return row["base"].float() + CAP * torch.tanh(d / CAP)


def masks(row):
    labels = row["labels"]
    if set(labels) != set(row["moves"]):
        raise ValueError("label/legal support mismatch")
    get = lambda key: torch.tensor([bool(labels[m].get(key)) for m in row["moves"]])
    return get("mate_now"), get("opponent_mates"), (get("checking_mate_two") | get("quiet_mate_two"))


def pair_loss(z, good, bad):
    if not good.any() or not bad.any():
        return z.sum() * 0.0
    return F.softplus(1.0 + z[bad][:, None] - z[good][None, :]).mean()


def objective(model, row, tactical=True):
    z = model(row)
    base = row["base"].float()
    lp, prior = z.log_softmax(0), base.log_softmax(0)
    kl = (prior.exp() * (prior - lp)).sum()
    mate, loses, two = masks(row)
    y = int(row["y"])
    # The historical move remains the style anchor except when proven to
    # permit immediate mate. Unknown lines never become negative labels
    # merely because they lose material or look unusual.
    loss = .75 * kl + (.4 * -lp[y] if not loses[y] else z.sum() * 0.0)
    if tactical:
        loss = loss + 2.0 * pair_loss(z, ~loses, loses)
        loss = loss + 1.5 * pair_loss(z, mate, ~mate)
        # Prefer a certified two-move combination over an unproven line,
        # only when there is no immediate mate. This is a soft training
        # target, not a runtime veto on longer or speculative combinations.
        if not mate.any():
            loss = loss + .75 * pair_loss(z, two, ~two)
    return loss


def informative(row):
    mate, loses, two = masks(row)
    return bool((mate.any() and (~mate).any()) or (loses.any() and (~loses).any())
                or (not mate.any() and two.any() and (~two).any()))


def validate_action_space(rows, action_count):
    for row in rows:
        idx = row["idx"]
        if row["action_count"] != action_count:
            raise ValueError("native policy width changed")
        if idx.ndim != 1 or len(idx) != len(row["moves"]) or len(idx) != len(row["base"]):
            raise ValueError("native policy action alignment mismatch")
        if not len(idx) or idx.min() < 0 or idx.max() >= action_count:
            raise ValueError("native action ID outside verified policy width")
        if len(set(idx.tolist())) != len(idx):
            raise ValueError("duplicate native action ID")


def fit(rows, seed, tactical, action_count, epochs=8):
    if not rows or not any(informative(r) for r in rows):
        raise ValueError("no informative tactical examples; expand training corpus")
    torch.manual_seed(seed)
    validate_action_space(rows, action_count)
    model = TacticalResidual(rows[0]["h"].shape[-1], action_count)
    opt = torch.optim.AdamW(model.parameters(), lr=.002, weight_decay=.05)
    rng = random.Random(seed)
    for _ in range(epochs):
        order = list(range(len(rows)))
        rng.shuffle(order)
        for start in range(0, len(order), 16):
            batch = [rows[i] for i in order[start:start+16]]
            weights = [3.0 if informative(r) else 1.0 for r in batch]
            loss = sum(w*objective(model, r, tactical) for w,r in zip(weights,batch))/sum(weights)
            opt.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.)
            opt.step()
    return model.eval()


@torch.no_grad()
def metrics(rows, model=None):
    if not rows:
        raise ValueError("empty evaluation")
    out = dict(positions=len(rows), exact=0, nll=0., changed=0,
               mate_opportunities=0, mate_found=0, avoidable_mate_positions=0,
               avoidable_mate_blunders=0, certified_mate_two_selected=0,
               quiet_mate_two_opportunities=0, quiet_mate_two_selected=0,
               nontactical_positions=0, nontactical_exact=0)
    by_game = {}
    for r in rows:
        base = r["base"].float()
        z = base if model is None else model(r)
        if not torch.isfinite(z).all():
            raise ValueError("nonfinite candidate logits")
        # Sorted native UCI list provides stable ties.
        pick, original, y = int(z.argmax()), int(base.argmax()), int(r["y"])
        mate, loses, two = masks(r)
        vals = dict(exact=int(pick==y), nll=float(-z.log_softmax(0)[y]),
                    changed=int(pick!=original),
                    mate_opportunities=int(mate.any()), mate_found=int(mate[pick]),
                    avoidable_mate_positions=int(loses.any() and (~loses).any()),
                    avoidable_mate_blunders=int(loses[pick] and (~loses).any()),
                    certified_mate_two_selected=int(two[pick]),
                    quiet_mate_two_opportunities=int(any(x.get("quiet_mate_two") for x in r["labels"].values())),
                    quiet_mate_two_selected=int(bool(r["labels"][r["moves"][pick]].get("quiet_mate_two"))),
                    nontactical_positions=int(not informative(r)),
                    nontactical_exact=int(not informative(r) and pick==y))
        for k,v in vals.items():
            out[k] += v
        g = by_game.setdefault(r["game"], dict.fromkeys(vals, 0))
        for k,v in vals.items():
            g[k] += v
    out["nll"] /= len(rows)
    out["by_game"] = by_game
    return out


def run(args):
    from research.unseen_benchmark import read_games, key, overlap, ranked
    from research.v7_causal_benchmark import load_v6_adapter
    from research.v7_final_sequence import extract
    from chessds_dsc import PositionInput
    from server import FrozenPolicy
    from safetensors.torch import save_file
    for p in (args.train, args.dev):
        if any("reserve" in q.casefold() for q in p.resolve().parts):
            raise ValueError("sealed reserve is not an input")
    if hashlib.sha256(args.v6.read_bytes()).hexdigest() != V6_SHA:
        raise ValueError("wrong v6 research adapter")
    tr, dv = [list(read_games(p)) for p in (args.train,args.dev)]
    if not tr or not dv or overlap([key(g) for g in tr],[key(g) for g in dv]):
        raise ValueError("training/development game overlap or empty corpus")
    anchors = {k:read_anchors(p,args.games,args.per_game)
               for k,p in (("train",args.train),("dev",args.dev))}
    seen = {(" ".join(a[2].fen().split()[:4])) for a in anchors["train"]}
    prefixes = {a[4] for a in anchors["train"]}
    anchors["dev"] = [a for a in anchors["dev"] if a[4] not in prefixes
                      and " ".join(a[2].fen().split()[:4]) not in seen]
    if not all(anchors.values()):
        raise ValueError("no disjoint post-opening anchors")
    ref = FrozenPolicy(args.assets,args.threads)
    load_v6_adapter(ref,args.v6)
    ref.model.model.requires_grad_(False)
    rows = {}
    for k, part in anchors.items():
        rows[k] = extract(ref.model, [[a] for a in part],args.batch)
        for start in range(0,len(part),args.batch):
            mini=part[start:start+args.batch]
            predictions=ref.model.predict_batch([PositionInput(a[2]) for a in mini])
            for row,a,pred in zip(rows[k][start:start+args.batch],mini,predictions,strict=True):
                _, probs=ranked(ref,a[2],pred)
                if set(probs)!=set(row["moves"]):
                    raise ValueError("native policy/legal mismatch")
                expected=torch.tensor([probs[m] for m in row["moves"]])
                if not torch.allclose(row["base"].softmax(0),expected,atol=2e-6,rtol=2e-5):
                    raise ValueError("native policy extraction mismatch")
                row["labels"]=tactical_labels(a[2])
    # Use the full native policy output dimension, not an assumed move
    # vocabulary or the largest observed index in either data split.
    action_count = int(rows["train"][0]["action_count"])
    for part in rows.values():
        validate_action_space(part, action_count)
    print("verified native action count", action_count, flush=True)
    args.out.mkdir(parents=True,exist_ok=False)
    report = dict(action_count=action_count, reference="frozen v6 depth-8/rank-8 research adapter",
                  checkpoint_sha256=V6_SHA,
                  train_sha256=hashlib.sha256(args.train.read_bytes()).hexdigest(),
                  dev_sha256=hashlib.sha256(args.dev.read_bytes()).hexdigest(),
                  baseline=metrics(rows["dev"]), candidates={},
                  train_informative=sum(informative(r) for r in rows["train"]),
                  dev_informative=sum(informative(r) for r in rows["dev"]),
                  train_positions=len(rows["train"]),
                  dev_positions=len(rows["dev"]),
                  train_games=len({r["game"] for r in rows["train"]}),
                  dev_games=len({r["game"] for r in rows["dev"]}),
                  status="exploratory; no release or Elo claim")
    print("informative train/dev", report["train_informative"], report["dev_informative"], flush=True)
    # Same anchors, seeds and optimizer for imitation-only control and
    # tactical treatment. No tuning on development data.
    for seed in SEEDS:
        for tactical in (False,True):
            name=f'{"tactical" if tactical else "control"}-{seed}'
            model=fit(rows["train"],seed,tactical,action_count)
            report["candidates"][name]=metrics(rows["dev"],model)
            save_file(model.state_dict(),args.out/f"{name}.safetensors",
                      metadata={"v6_sha256":V6_SHA,"experiment":"offline-tactical","action_count":str(action_count)})
    (args.out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    # Emit concise aggregate metrics for both seeds and matched controls.
    # Per-game evidence remains in the uploaded report.
    summary = {k:v for k,v in report.items() if k not in ("baseline","candidates")}
    summary["baseline"] = {k:v for k,v in report["baseline"].items() if k!="by_game"}
    summary["candidates"] = {name:{k:v for k,v in result.items() if k!="by_game"}
                             for name,result in report["candidates"].items()}
    print(json.dumps(summary,allow_nan=False),flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("assets","v6","train","dev","out"):
        p.add_argument("--"+name,type=Path,required=True)
    for name,default in (("games",64),("per-game",8),("threads",2),("batch",8)):
        p.add_argument("--"+name,type=int,default=default)
    a=p.parse_args()
    if min(a.games,a.per_game,a.threads,a.batch)<1:
        p.error("positive sample sizes required")
    run(a)


if __name__=="__main__":
    main()
