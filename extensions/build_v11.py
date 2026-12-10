"""Build the v11 client; backend deployment/version remains separate."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from extensions.build_v10 import build


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--key-source', type=Path)
    args = p.parse_args()
    print(json.dumps(build(args.output,args.key_source,ROOT/'extensions/tal-v11.user.js')))
