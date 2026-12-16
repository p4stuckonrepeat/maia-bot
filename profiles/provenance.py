"""Compare release state dicts against a separately downloaded reference."""
import hashlib
import sys
from pathlib import Path
import torch
from profiles.pack import HASHES

BASE_SHA = '3fc6181d5db789b45a15305732148757ae74efa3e0028e81ba335b462dac45c2'


def read(path, digest):
    with path.open('rb') as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != digest:
            raise ValueError(f'Unexpected file {path}')
    ck = torch.load(path, weights_only=True, map_location='cpu', mmap=True)
    print(path, ck.get('info', {}))
    return {k.replace('smolgen', 'gab'): v for k, v in ck.get('model_state_dict', ck).items()}


if __name__ == '__main__':
    torch.set_num_threads(1)
    directory = Path(sys.argv[1])
    base = read(directory / 'base.pt', BASE_SHA)
    for name, digest in HASHES.items():
        state = read(directory / f'{name}-79m.pt', digest)
        assert base.keys() == state.keys()
        changed = [k for k in state if not torch.equal(state[k], base[k])]
        print(len(changed), 'of', len(state), 'changed tensors',
              sorted(set('.'.join(k.split('.')[:3]) for k in changed)))
        packed = torch.load(directory / f'{name}.fp32.pt', map_location='cpu', weights_only=True, mmap=True)
        assert state.keys() == packed.keys()
        assert all(torch.equal(v.half().float() if v.is_floating_point() else v, packed[k]) for k,v in state.items())
        print('FP32 mapping verified')
