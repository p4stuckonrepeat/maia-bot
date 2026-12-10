"""Explicit, unqualified research adapter loading; the default policy stays frozen."""
import torch
from torch import nn


class Residual(nn.Module):
    def __init__(self, base, rank=4):
        super().__init__()
        self.base = base
        self.a = nn.Linear(base.in_features, rank, bias=False)
        self.b = nn.Linear(rank, base.out_features, bias=False)
        nn.init.normal_(self.a.weight, std=.01)
        nn.init.zeros_(self.b.weight)
        self.enabled = True

    def forward(self, x):
        return self.base(x)+(self.b(self.a(x))/self.a.out_features if self.enabled else 0)


def install(model):
    model.requires_grad_(False)
    adapters = []
    for block in model.blocks[-2:]:
        for name in ('qkv', 'proj', 'fc1', 'fc2'):
            module = Residual(getattr(block, name))
            setattr(block, name, module)
            adapters.append(module)
    for name in ('q', 'k'):
        module = Residual(getattr(model.policy, name))
        setattr(model.policy, name, module)
        adapters.append(module)
    return adapters


def load_adapter(ref, path):
    data = torch.load(path, map_location='cpu', weights_only=True)
    if (data.get('protocol'), data.get('rank'), data.get('depth')) != ('tal11-neural-sequence-v1', 4, 2):
        raise ValueError('unsupported research adapter')
    install(ref.net.model)
    actual = {n: p for n, p in ref.net.model.named_parameters() if p.requires_grad}
    supplied = data['parameters']
    if set(actual) != set(supplied):
        raise ValueError('adapter parameter support differs')
    for name, p in actual.items():
        tensor = supplied[name]
        if tensor.shape != p.shape or not torch.isfinite(tensor).all():
            raise ValueError('invalid research adapter tensor')
    with torch.no_grad():
        for name, p in actual.items():
            p.copy_(supplied[name])
    ref.net.model.eval()
    ref.net.model.requires_grad_(False)
    return ref
