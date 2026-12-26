#!/bin/sh
set -eu
cd /toby
for f in package.json package-lock.json toby.mjs elo.mjs; do
    curl -fsSL --retry 3 "https://raw.githubusercontent.com/Yosha87/Toby/868cdbba26e4568732ac3a828548c8e902a2048a/js/$f" -o "$f"
done
for f in toby2_b.body.b8lot.onnx toby2_b.heads.onnx; do
    curl -fsSL --retry 3 "https://toby.tribychess.org/onnx/2.1/$f" -o "$f"
done
sha256sum -c <<'HASHES'
4cdc78fe05354d228aeb698f2af5882775ac413ca61df5dfe84bb2c93a9756d0  package.json
443f66b5eac0bf7a520bbe9db97f7d703e63364daa8e9365341a4090a97d5ab5  package-lock.json
ebc2b5d37afa090f99f50e7b85d538db1e4b280defd91b8db1d422a96637251b  toby.mjs
d57bb0ff111585ce70f776fbe40293edd5e3b4c8589e5e9252bc9ec147ba01cd  elo.mjs
3908b6fc75f24849d7306e3c15b89612871472d6f5386b6ad2dd41d456856894  toby2_b.body.b8lot.onnx
1b39b91ee3e4d4a34a4f9241b8dc578a4d433db8d702bedac24da30cb7293075  toby2_b.heads.onnx
HASHES
npm ci --ignore-scripts --no-audit --no-fund
