#!/usr/bin/env bash
set -euo pipefail
arm="$1"
if [[ "$arm" == all || "$arm" == maia-tal-79m ]]; then
  gh release download tal-v2-model --pattern tal-v2-79m.pt --dir "$RUNNER_TEMP"
  echo "6981e5fee2be88e83cf161b1e5423c8ae1e21a0044d1c57a572add0546a3be62  $RUNNER_TEMP/tal-v2-79m.pt" | sha256sum -c
fi
if [[ "$arm" != maia-tal-79m ]]; then
  python -m research.v6_independent.foundation_assets "$RUNNER_TEMP/dsc" --fetch
fi
if [[ "$arm" == all || "$arm" == dsc-150m-tal-adapter ]]; then
  gh api "repos/$GITHUB_REPOSITORY/actions/artifacts/16165382331/zip" > "$RUNNER_TEMP/v6.zip"
  echo "f9db9fe4302ec8fb27964452f7a4b157ee420ab587de0d79fe9b023343dc3773  $RUNNER_TEMP/v6.zip" | sha256sum -c
  python - <<'PY'
import os,zipfile,hashlib
from pathlib import Path
root=Path(os.environ["RUNNER_TEMP"])
with zipfile.ZipFile(root/"v6.zip") as z:
    names=[n for n in z.namelist() if Path(n).name=="policy_distill.pt"]
    assert len(names)==1
    data=z.read(names[0])
    assert hashlib.sha256(data).hexdigest()=="9115e11b58b89772cfade96b4a86444ee541c64c81fe804a0b248db5217b8774"
    (root/"policy_distill.pt").write_bytes(data)
PY
fi
curl --fail --location --retry 3 https://github.com/official-stockfish/Stockfish/releases/download/sf_17.1/stockfish-ubuntu-x86-64-avx2.tar -o "$RUNNER_TEMP/sf.tar"
mkdir "$RUNNER_TEMP/sf"
tar -xf "$RUNNER_TEMP/sf.tar" -C "$RUNNER_TEMP/sf"
SF=$(find "$RUNNER_TEMP/sf" -type f -name stockfish-ubuntu-x86-64-avx2)
test -n "$SF"
echo "7fecbc0b26454b62be5e3b237b58dc5666401b56e520aeb1b0bf8f53fa8f2ef3  $SF" | sha256sum -c
chmod +x "$SF"
echo "SF=$SF" >> "$GITHUB_ENV"
