"""Optional pinned Maia move priors for the ChessDS practice selector.

No Maia import or checkpoint I/O occurs on the default single-model path.
Enable DS practice priors only in an image with the separately packed assets.
"""
import hashlib
import logging
import os
from pathlib import Path

from .history import history_for_board

LOG = logging.getLogger("uvicorn.error")
PACKED_SHA256 = {
    "tal.half.pt": "f682358b0f2b72d572cd69d0f011f3afff4f25aa408b88bc58f71f70d48304d1",
    "hikaru.half.pt": "1fc7c8b6eca92196da616c4a605faa076b21aa05c0ee5ba50cb82b9e7498e903",
}


class MaiaPrior:
    """Reuse the pinned legacy CPU loader/history path without altering it."""

    def __init__(self):
        # The existing loader resolves MODEL_DIR itself, so verification and
        # inference must use that exact location.
        directory = Path(os.getenv("MODEL_DIR", "/models"))
        for name, digest in PACKED_SHA256.items():
            with (directory / name).open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                    raise ValueError(f"Unverified packed Maia checkpoint: {name}")
        from .policy import Policy
        # Packed weights keep both personalities resident; service lock owns
        # serialization. Inference reuses the bounded profile/FEN/history cache.
        self.policy = Policy()
        for profile in ("tal", "hiraku"):
            self.policy.load(profile)

    def predict(self, board, *, profile, time_control):
        # The archived Maia profiles are not trained with a separate DSC
        # time-control enum. The DSC base still sees the explicit clock mode.
        return self.policy.logits(
            profile, board.fen(), history_for_board(board), use_opening_cache=False
        )


def prior_requested():
    """Honor explicit opt-out. Discover a complete local pair on standalone installs."""
    setting = os.getenv("DSC_MAIA_PRIOR")
    if setting is not None:
        return setting == "1"
    directory = Path(os.getenv("MODEL_DIR", "/models"))
    return all((directory / name).is_file() for name in PACKED_SHA256)


def optional_maia_prior():
    """Only opt in to a local, pinned pair; never download at startup."""
    if not prior_requested():
        return None
    try:
        return MaiaPrior()
    except (OSError, ValueError, RuntimeError, ImportError) as error:
        LOG.warning("Optional Maia prior unavailable (%s); using distinct feature profiles", type(error).__name__)
        return None
