"""Single frozen-candidate audit on a separately held completed-game corpus."""
import argparse
import hashlib
import json
from pathlib import Path
import torch

from research.strategic_pilot import Residual, cache, metrics, paired_ci
from research.unseen_benchmark import read_games, distinct, key, fingerprint, overlap

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("assets","train-pgn","dev-pgn","reserve-pgn","checkpoint","output"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--checkpoint-sha256",required=True)
    p.add_argument("--reserve-sha256",required=True)
    p.add_argument("--player",default="Tal")
    a=p.parse_args()
    if a.output.exists():
        p.error("output already exists; preserve the first evaluation")
    for path,expected in [(a.checkpoint,a.checkpoint_sha256),(a.reserve_pgn,a.reserve_sha256)]:
        if hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
            raise ValueError(f"Frozen file digest mismatch: {path}")
    ck=torch.load(a.checkpoint,map_location="cpu",weights_only=True)
    tr=[key(g) for g in distinct(read_games(a.train_pgn))]
    dev=[key(g) for g in distinct(read_games(a.dev_pgn))]
    if fingerprint(tr)!=ck["train_fingerprint"] or fingerprint(dev)!=ck["dev_fingerprint"]:
        raise ValueError("Reference corpus mismatch")
    games=list(distinct(read_games(a.reserve_pgn)))
    if not games or overlap(tr+dev,[key(g) for g in games]):
        raise ValueError("Missing or overlapping reserve")
    from server import FrozenPolicy
    groups=cache(games,FrozenPolicy(a.assets,2),a.player,ck["window"])
    model=Residual(groups[0][0][0].shape[1])
    model.load_state_dict(ck["state"],strict=True)
    model.eval()
    base=metrics(None,groups)
    candidate=metrics(model,groups)
    ci=paired_ci(candidate,base)
    report={"baseline":base,"candidate":candidate,"paired_top1_delta_95ci":ci,
            "reserve_fingerprint":fingerprint([key(g) for g in games]),
            "checkpoint_sha256":a.checkpoint_sha256,"reserve_sha256":a.reserve_sha256,
            "positive_imitation_evidence":ci[0]>0,
            "note":"Not release approval. Independent game quality, WDL, motifs and defensive regressions still require auditing. Foundation pretraining overlap unknown."}
    with a.output.open("x") as f:
        json.dump(report,f,indent=2,allow_nan=False)
    print(json.dumps(report,indent=2,allow_nan=False))

if __name__=="__main__":
    main()
