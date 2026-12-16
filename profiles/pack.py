"""Convert the release weights once, outside the 1 GB runtime."""
import sys
import hashlib
from pathlib import Path
import torch
from maia3.uci import load_model, parse_args

HASHES = {
    "tal": "6ad2a5cc37dbc271ad0489837f6299e9221977480a93aaf3d7bc7c5639868834",
    "hikaru": "5c9770f040872ddd4d46aca80395e28b6f9fdb72eb232a4df56c03fb1039e03c",
}

def pack(folder, name):
    path = folder / f"{name}-79m.pt"
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != HASHES[name]:
            raise RuntimeError(f"Review changed release for {name}")
    cfg = parse_args(["--model", "maia3-79m", "--checkpoint", str(path), "--device", "cpu"])
    model = load_model(cfg).half()
    torch.save(model.state_dict(), folder / f"{name}.half.pt")

if __name__ == "__main__":
    torch.set_num_threads(1)
    for name in HASHES:
        pack(Path(sys.argv[1]), name)
