"""Two resident compact checkpoints, one forward pass for all legal moves."""
import json
import os
from functools import lru_cache
from pathlib import Path

import torch
import yaml
from maia3.uci import Maia3UCIEngine, MAIA3Model, parse_args, get_legal_moves_mask

torch.set_num_threads(1)
ROOT = Path(__file__).resolve().parents[1]
CONFIG = {p: yaml.safe_load((ROOT / f"config-{name}.yml").read_text())
          for p, name in (("tal", "tal"), ("hiraku", "hikaru"))}


class FloatWeight(torch.nn.Module):
    """Expand only the current parameter, keeping both packed models in memory."""

    def forward(self, weight):
        return weight.float()


def expand_on_use(model):
    # Snapshot before registration adds parametrization submodules.
    for module in list(model.modules()):
        for name, weight in list(module.named_parameters(recurse=False)):
            if weight.dtype == torch.float16:
                torch.nn.utils.parametrize.register_parametrization(
                    module, name, FloatWeight(), unsafe=True)
        for name, buf in list(module.named_buffers(recurse=False)):
            if buf.dtype == torch.float16:
                setattr(module, name, buf.float())
    return model


class Policy:
    def __init__(self):
        self.verified = set()
        self.active = None
        self.engines = {}
        cache = ROOT / "opening-logits.json"
        self.openings = json.loads(cache.read_text()) if cache.exists() else {}

    def opening(self, profile, fen):
        # Maia consumes board tokens without move counters. Stockfish gets the full FEN.
        return self.openings.get(profile, {}).get(fen.rsplit(" ", 2)[0])

    @staticmethod
    def filename(profile):
        return CONFIG[profile]["maia"]["checkpoint"].replace("-79m.pt", ".half.pt")

    def load(self, profile):
        if profile in self.engines:
            self.active = profile
            return self.engines[profile]
        cfg = CONFIG[profile]["maia"]
        path = Path(os.getenv("MODEL_DIR", "/models")) / self.filename(profile)
        e = Maia3UCIEngine(parse_args(["--model", cfg["model"], "--device", "cpu"]))
        with torch.device("meta"):
            model = MAIA3Model(e.cfg)
        model.load_state_dict(torch.load(path, weights_only=True, mmap=False, map_location="cpu"),
                              strict=True, assign=True)
        e.model = expand_on_use(model).eval()
        self.engines[profile], self.active = e, profile
        return e

    @lru_cache(maxsize=5000)
    @torch.inference_mode()
    def logits(self, profile, fen):
        cached = self.opening(profile, fen)
        if cached is not None:
            return cached
        e = self.load(profile)
        cfg = CONFIG[profile]["maia"]
        e.cmd_position("position fen " + fen)
        tokens = e._tokens_from_history(e.history).unsqueeze(0).float()
        elos = [torch.tensor([cfg[k]], dtype=torch.float32) for k in ("elo", "oppo_elo")]
        raw = e.model(tokens, *elos)[0][0].float()
        mask = get_legal_moves_mask(e.board, e.all_moves_dict)
        ids = mask.nonzero().flatten()
        legal = raw[ids]
        if not legal.isfinite().all() or len(ids) != e.board.legal_moves.count():
            raise RuntimeError("Invalid Maia policy")
        self.verified.add(profile)
        return {e._move_from_index(i).uci(): value for i, value in
                zip(ids.tolist(), legal.log_softmax(0).tolist())}
