"""Verify, or explicitly fetch at image build time, the official DSC-150M v1 pair."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
from urllib.request import urlopen

WEIGHTS='dsc-150m-v1.safetensors'
CONFIG='dsc-150m-v1.json'
SOURCE='https://huggingface.co/ChessDS/DSC-150M/resolve/v1/'
EXPECTED={WEIGHTS:('66b21d7882bb3fb9737bc798e709671325838e5469ed6bfcf114b3abbcb48e24',603663000),
          CONFIG:('6916d0ed2b33a4f41c71e704bd23f3ebd6676759d70d5e3b009a6a39d3315e42',None)}

def verify_file(path, name):
    expected,size=EXPECTED[name]
    if (size is not None and path.stat().st_size!=size) or path.stat().st_size>(size or 10000):
        raise ValueError(f'{name}: unexpected size')
    with path.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=expected:
            raise ValueError(f'{name}: SHA-256 mismatch')

def verify(root):
    for name in EXPECTED: verify_file(root/name,name)
    config=json.loads((root/CONFIG).read_text())
    if config.get('weights_sha256')!=EXPECTED[WEIGHTS][0]:
        raise ValueError('configuration/weight SHA-256 mismatch')
    return root/WEIGHTS

def fetch(root):
    root.mkdir(exist_ok=True,parents=True)
    for name,(_,size) in EXPECTED.items():
        dest=root/name
        if not dest.exists():
            temp=None
            try:
                with urlopen(SOURCE+name+'?download=true',timeout=120) as r, tempfile.NamedTemporaryFile(dir=root,delete=False) as w:
                    temp=Path(w.name); written=0
                    while chunk:=r.read(1024*1024):
                        written+=len(chunk)
                        if written>(size or 10000): raise ValueError(f'{name}: oversized download')
                        w.write(chunk)
                verify_file(temp,name); temp.replace(dest)
            finally:
                if temp: temp.unlink(missing_ok=True)
        verify_file(dest,name)
    return verify(root)

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('directory',type=Path); a.add_argument('--fetch',action='store_true')
    ns=a.parse_args(); print((fetch if ns.fetch else verify)(ns.directory))
