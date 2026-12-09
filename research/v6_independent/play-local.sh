#!/usr/bin/env bash
# Local, isolated practice only. No external game input or web server.
set -euo pipefail
cd "$(dirname "$0")/../.."
ARM="${1:-latent}"
COLOR="${2:-white}"
case "$ARM" in native|geometry|latent) ;; *) echo "Use native, geometry or latent" >&2; exit 2;; esac
case "$COLOR" in white|black) ;; *) echo "Use white or black" >&2; exit 2;; esac
PYTHON="${PYTHON:-python3.12}"
ROOT="${TAL_PRACTICE_DIR:-$HOME/.cache/tal-dsc-practice}"
mkdir -p "$ROOT"
if [[ ! -x "$ROOT/venv/bin/python" ]]; then
  "$PYTHON" -m venv "$ROOT/venv"
fi
P="$ROOT/venv/bin/python"
"$P" -m pip install 'torch==2.8.0+cpu' --index-url https://download.pytorch.org/whl/cpu
"$P" -m pip install chess==1.11.2 numpy==2.3.5 safetensors==0.8.0 requests pyyaml git+https://github.com/CSSLab/maia3@1e13597c42d4858b7cfd7cfdae01e297263364b2 https://github.com/ChessDS/chessds-dsc/archive/229ef4291c38c088a9fd3a410e4c0e926a20cea1.tar.gz
"$P" -m research.v6_independent.foundation_assets "$ROOT/dsc" --fetch
args=()
if [[ "$ARM" != native ]]; then
  # The exact experimental artifact is pinned, and access requires the
  # repository owner's authenticated GitHub CLI. Never use a fallback head.
  command -v gh >/dev/null || { echo "Install GitHub CLI and sign in first." >&2; exit 2; }
  gh auth status
  tmp="$(mktemp -d "$ROOT/readout.XXXXXXXX")"
  trap 'rm -rf "$tmp"' EXIT
  gh api repos/p4stuckonrepeat/maia-bot/actions/artifacts/16317797823/zip > "$tmp/readouts.zip"
  echo "222fb6bf6b035f7927dcee371483265c8829a0db789e887098f9a30f407b5d64  $tmp/readouts.zip" | sha256sum -c
  "$P" - "$tmp" <<'PY'
import json,sys,zipfile
from pathlib import Path
p=Path(sys.argv[1])
with zipfile.ZipFile(p/"readouts.zip") as z:
    data=z.read("experimental-readouts.json")
    if len(data)>1000000:raise ValueError("unexpected readout size")
    obj=json.loads(data)
    if obj["source_commit"]!="54e04b8b466d8d717f623fead37d443dbc803089" or obj["model_sha256"]!="66b21d7882bb3fb9737bc798e709671325838e5469ed6bfcf114b3abbcb48e24":raise ValueError("unexpected source")
    (p/"experimental-readouts.json").write_bytes(data)
PY
  args+=(--head "$tmp/experimental-readouts.json")
fi
pgn="$ROOT/practice-$(date -u +%Y%m%dT%H%M%SZ)-$$.pgn"
echo "Local practice, experimental and not qualified. Saved game: $pgn"
"$P" -m research.v6_independent.experimental_opponent practice --checkpoint "$ROOT/dsc/dsc-150m-v1.safetensors" --arm "$ARM" --color "$COLOR" --pgn "$pgn" "${args[@]}"
