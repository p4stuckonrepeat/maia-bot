"""Pinned foundations for isolated completed-game comparison only."""
from pathlib import Path
import hashlib, math
import torch
from torch import nn
from research.v6_independent import model as maia, foundation_assets as assets
ARMS=("maia-tal-79m","dsc-150m","dsc-150m-tal-adapter")
ADAPTER_SHA="9115e11b58b89772cfade96b4a86444ee541c64c81fe804a0b248db5217b8774"
def sha(p):
    with Path(p).open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
class LoRA(nn.Module):
    def __init__(self,base,rank):
        super().__init__()
        self.base=base
        self.a=nn.Linear(base.in_features,rank,bias=False)
        self.b=nn.Linear(rank,base.out_features,bias=False)
        nn.init.zeros_(self.b.weight)
    def forward(self,x):return self.base(x)+self.b(self.a(x))
class DSCReference:
    def __init__(self,net):self.net=net
    @torch.inference_mode()
    def weights(self,b):
        p={u:float(v) for u,v in self.net.predict(b).moves.items()}
        if set(p)!={m.uci() for m in b.legal_moves} or any(not math.isfinite(v) or v<0 for v in p.values()) or abs(sum(p.values())-1)>2e-6:
            raise ValueError("DSC legal distribution mismatch")
        return p
    def __call__(self,b,rng=None):
        p=self.weights(b)
        return min(p,key=lambda u:(-p[u],u))
def load(checkpoint_path,arm,threads=2,mode="practice",style=False,book=False,adapter_path=None):
    if arm not in ARMS or style or book or mode!="practice":
        raise ValueError("only matched native standalone controls are supported")
    if arm==ARMS[0]:
        return maia.load(checkpoint_path,threads=threads,mode=mode,style=False,book=False)
    from chessds_dsc import DSC
    from chessds_dsc.checkpoint import read_config
    from chessds_dsc.model import DSCConfig,DSCModel,TOKEN_DIM,N_SQUARES,_LAST_RANK_START,_PENULTIMATE_RANK_START
    from safetensors.torch import load_file
    torch.set_num_threads(threads)
    torch.set_num_interop_threads(1)
    weights=assets.verify(Path(checkpoint_path).parent)
    if weights.resolve()!=Path(checkpoint_path).resolve():raise ValueError("unexpected DSC path")
    config=read_config(weights)
    cfg=DSCConfig.from_dict(config["architecture"])
    with torch.device("meta"):
        net=DSCModel(cfg)
    net.load_state_dict(load_file(str(weights),device="cpu"),strict=True,assign=True)
    squares=torch.arange(N_SQUARES)
    last=(squares>=_LAST_RANK_START).float().reshape(1,N_SQUARES,1)
    penultimate=(squares>=_PENULTIMATE_RANK_START)&(squares<_LAST_RANK_START)
    net.policy.last_rank=last
    net.policy.promo_pairs=(penultimate.float().reshape(N_SQUARES,1)*last.reshape(1,N_SQUARES)).reshape(1,N_SQUARES,N_SQUARES,1)
    net.token_scale=torch.ones(TOKEN_DIM);net.token_scale[-1]=.01
    if not cfg.square_embedding:net.square_emb=torch.zeros(1,cfg.width)
    if any(t.device.type!="cpu" for t in (*net.parameters(),*net.buffers())):raise ValueError("unbound tensors")
    if arm==ARMS[2]:
        if not adapter_path or sha(adapter_path)!=ADAPTER_SHA:raise ValueError("adapter digest mismatch")
        ck=torch.load(adapter_path,map_location="cpu",weights_only=True)
        if (ck["depth"],ck["rank"])!=(8,8):raise ValueError("unexpected adapter dimensions")
        net.requires_grad_(False)
        for block in net.blocks[-8:]:
            for n in ("qkv","proj","fc1","fc2"):setattr(block,n,LoRA(getattr(block,n),8))
        actual={n:p for n,p in net.named_parameters() if p.requires_grad}
        if set(actual)!=set(ck["lora"]):raise ValueError("adapter key mismatch")
        with torch.no_grad():
            for n,p in actual.items():p.copy_(ck["lora"][n])
    net.eval()
    ref=DSC(net,config,torch.device("cpu"))
    if not ref.uses_history:raise ValueError("history missing")
    return DSCReference(ref)
