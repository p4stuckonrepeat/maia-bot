"""Reproduce the historical split offline and stream matched FP32 ChessDS/v6 scores."""
import argparse
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sys
import time

import chess.pgn
import numpy as np
import torch

from chessds_dsc.predictor import PositionInput
from research import prepare_pilot
from research.unseen_benchmark import read_games, key, fingerprint, overlap, side_for
from research.v7_causal_benchmark import load_v6_adapter

SOURCE_SHA = "4fef900575a39450bfe953fd60ede363c2d72994fdf388494374d68708588afd"

def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

@contextmanager
def local_archive(archive, output):
    urlopen, argv = prepare_pilot.urlopen, sys.argv
    def open_local(request, **kwargs):
        if request.full_url != prepare_pilot.SOURCE:
            raise ValueError("unexpected archive request")
        return archive.open("rb")
    prepare_pilot.urlopen = open_local
    sys.argv = ["prepare_pilot", "--output", str(output), "--train-games", "368", "--dev-games", "48"]
    try:
        yield
    finally:
        prepare_pilot.urlopen, sys.argv = urlopen, argv

def prepare(a):
    if digest(a.archive) != SOURCE_SHA:
        raise ValueError("verified PGN Mentor archive hash mismatch")
    root = a.output / "pilot"
    if not root.exists():
        with local_archive(a.archive, root):
            prepare_pilot.main()
    m = json.loads((root / "manifest.json").read_text())
    prior = list(read_games(root / "train.pgn"))
    screen = list(read_games(root / "dev.pgn"))
    pk, sk = [key(g) for g in prior], [key(g) for g in screen]
    if (m["source_sha256"] != SOURCE_SHA or len(pk) != 368 or len(sk) != 48
        or m["train_fingerprint"] != fingerprint(pk) or m["dev_fingerprint"] != fingerprint(sk)
        or len(set(pk + sk)) != 416 or overlap(pk, sk)):
        raise ValueError("corpus mismatch")
    groups = {"fit": list(enumerate(prior[:192])), "dev": list(enumerate(prior[192:224], 192)),
              "screen": list(enumerate(screen, 368))}
    ck = torch.load(a.v6_internal, map_location="cpu", weights_only=True)
    for name in groups:
        keys = [key(g) for _, g in groups[name]]
        if name != "screen" and ck[{"fit":"train", "dev":"dev"}[name]+"_fingerprint"] != fingerprint(keys):
            raise ValueError("v6 artifact split mismatch")
        with (a.output / (name+".pgn")).open("w") as f:
            for _, g in groups[name]:
                print(g.accept(chess.pgn.StringExporter(headers=True, variations=False, comments=False)), file=f, end="\n\n")
    return groups, m

def targets(games, sample):
    for i, g in games:
        score = key(g)
        gid = hashlib.sha256(" ".join(score).encode()).hexdigest()
        b, side = g.board(), side_for(g, "Tal")
        game = []
        for ply, move in enumerate(g.mainline_moves()):
            if b.turn == side:
                game.append(({"game_id": gid, "game_index": i, "ply": ply, "fen": b.fen(),
                              "fen_key": " ".join(b.fen().split()[:4]), "actual": move.uci()}, b.copy(stack=True)))
            b.push(move)
        if sample:
            mid = [(row, b) for row,b in game if row["ply"] >= 20 and len(b.piece_map()) >= 14]
            # Do not silently use opening/endgame rows to fill a short game.
            if len(mid) > sample:
                indices = np.linspace(0, len(mid)-1, sample+2, dtype=int)[1:-1]
                mid = [mid[j] for j in indices]
            game = mid
        yield from game

def collect(a, ref, items, path):
    dsc = ref.model
    net = dsc.model
    adapted = list(net.blocks[-8:])
    # Base copies share parameter storage with the original wrapped base layers.
    # Load both paths using exact FP32 arithmetic, and reuse the identical prefix once.
    import copy
    bare = []
    for block in adapted:
        block = copy.copy(block)
        block._modules = block._modules.copy()
        for name in ("qkv", "proj", "fc1", "fc2"):
            setattr(block, name, getattr(block, name).base)
        bare.append(block)
    verify = True
    start = time.monotonic()
    with path.open("w", buffering=1) as f, torch.inference_mode():
        for i in range(0, len(items), a.batch):
            rows, boards = zip(*items[i:i+a.batch])
            enc = [dsc._encode(PositionInput(b)) for b in boards]
            tok = torch.from_numpy(np.stack([e["tokens"] for e in enc]))
            legal = torch.from_numpy(np.stack([e["legal"] for e in enc]))
            fields = {
                n: torch.tensor([e[n] for e in enc], dtype=torch.float32 if n in ("elo_mover","elo_opp") else torch.int64)
                for n in ("elo_mover", "elo_opp", "tc", "rsys", "venue", "hist_count")
            }
            h = net.embed(tok, net.conditioning(**fields))
            for block in net.blocks[:-8]:
                h = block(h, net.gab_shared)
            results = []
            for blocks in (bare, adapted):
                x = h
                for block in blocks:
                    x = block(x, net.gab_shared)
                results.append(net.policy(net.ln_f(x)).float().masked_fill(~legal, float("-inf")).log_softmax(-1))
            if verify:
                original = dsc.predict_batch([PositionInput(b) for b in boards])
                for e, p, scores in zip(enc, original, results[1], strict=True):
                    for move, j in e["legal_pairs"]:
                        if abs(p.moves[move] - float(scores[j].exp())) > 2e-7:
                            raise ValueError("shared-prefix inference differs from v6 predict_batch")
                # Also run the native full-model FP32 reference through unwrapped modules.
                saved = net.blocks
                net.blocks = torch.nn.ModuleList(list(saved[:-8]) + bare)
                try:
                    original = dsc.predict_batch([PositionInput(b) for b in boards])
                finally:
                    net.blocks = saved
                for e, p, scores in zip(enc, original, results[0], strict=True):
                    for move, j in e["legal_pairs"]:
                        if abs(p.moves[move] - float(scores[j].exp())) > 2e-7:
                            raise ValueError("shared-prefix inference differs from base predict_batch")
                verify = False
            for j, (row, b, e) in enumerate(zip(rows, boards, enc, strict=True)):
                moves, ids = zip(*sorted(e["legal_pairs"]))
                if set(moves) != {m.uci() for m in b.legal_moves} or row["actual"] not in moves:
                    raise ValueError("legal mask or truth mismatch")
                aligned = [z[j, list(ids)].tolist() for z in results]
                print(json.dumps(row | {"moves": moves, "foundation_logits": aligned[0],
                                        "v6_logits": aligned[1]}, allow_nan=False, separators=(",",":")), file=f)
            if i == 0 or i // a.batch % 4 == 3:
                print(path.stem, min(i+a.batch,len(items)), "/", len(items), round(time.monotonic()-start,1), flush=True)
    return {"positions": len(items), "seconds": time.monotonic()-start, "sha256": digest(path)}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("archive", "assets", "v6-internal", "output"):
        p.add_argument("--"+name, type=Path, required=True)
    p.add_argument("--threads", type=int, default=3)
    p.add_argument("--batch", type=int, default=24)
    p.add_argument("--fit-games", type=int, default=64)
    p.add_argument("--sample", type=int, default=4)
    p.add_argument("--order", default="fit,screen,dev")
    p.add_argument("--prepare-only", action="store_true")
    a = p.parse_args()
    a.output.mkdir(parents=True, exist_ok=True)
    groups, m = prepare(a)
    report = {"source_sha256": SOURCE_SHA, "v6_sha256": digest(a.v6_internal),
              "score_type": "float32 full legal-support log-softmax; no FP16 prefix roundtrip",
              "sampling": "Fit: 64 evenly indexed games, up to 4 Tal decisions at ply>=20 and piece count>=14, evenly distributed in qualifying decisions. Dev and screen: all Tal decisions.",
              "partition": {name: {"games": len(g), "fingerprint": fingerprint([key(x) for _,x in g])}
                            for name,g in groups.items()}, "foundation_assets": {},
              "source_manifest": m, "complete": {},
              "note": "Game-disjoint exploratory screen, not proof of unknown pretraining overlap."}
    from assets import EXPECTED
    report["foundation_assets"] = EXPECTED
    out = a.output / "manifest.json"
    if out.exists():
        previous = json.loads(out.read_text())
        report["complete"] = previous.get("complete", {})
    def emit():
        tmp = out.with_suffix(".tmp")
        tmp.write_text(json.dumps(report,indent=2)+"\n")
        tmp.replace(out)
    emit()
    if a.prepare_only:
        return
    from server import FrozenPolicy
    ref = FrozenPolicy(a.assets, a.threads)
    load_v6_adapter(ref, a.v6_internal)
    for name in a.order.split(","):
        g = groups[name]
        if name == "fit":
            g = [g[i] for i in np.linspace(0,len(g)-1,a.fit_games,dtype=int)]
        rows = list(targets(g,a.sample if name == "fit" else None))
        scorepath = a.output / (name+".jsonl")
        report["complete"][name] = collect(a,ref,rows,scorepath)
        report["complete"][name]["selected_games"] = len({r["game_id"] for r,_ in rows})
        emit()

if __name__ == "__main__":
    main()
