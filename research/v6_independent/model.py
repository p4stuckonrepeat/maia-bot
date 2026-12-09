"""Offline-only reproduction of the pinned v6.0.1 review/practice decision rules."""
from collections import deque
from functools import lru_cache
import hashlib
from importlib.metadata import distribution
import json
import math
import os
from pathlib import Path
from types import SimpleNamespace
import chess
import torch

SHA='6981e5fee2be88e83cf161b1e5423c8ae1e21a0044d1c57a572add0546a3be62'
CODE='1e13597c42d4858b7cfd7cfdae01e297263364b2'
CHECKPOINT=Path('tal-v2-79m.pt')
REPO=Path(__file__).resolve().parents[2]
ELO={'club':1800,'advanced':2200,'master':2800}

class Policy:
    def __init__(self, net, cfg, opening, mode, strength, style, book):
        from maia3.utils import get_all_possible_moves
        self.net,self.cfg,self.opening=net,cfg,opening
        self.mode,self.strength,self.style,self.book=mode,strength,style,book
        self.indices={u:i for i,u in enumerate(get_all_possible_moves())}

    def _recorded(self, board):
        from bot.book import key
        entries=self.opening['white' if board.turn else 'black'].get(key(board),{})
        legal={m.uci() for m in board.legal_moves}
        return {u:n for u,n in entries.items() if u in legal and (self.mode=='study' or n>0)}

    def in_book(self, board):
        return bool(self._recorded(board)) and (self.mode!='practice' or board.fullmove_number<=12)

    @lru_cache(maxsize=512)
    @torch.inference_mode()
    def _neural(self, root, moves):
        from maia3.dataset import tokenize_board, get_historical_tokens, get_legal_moves_mask
        from maia3.utils import mirror_move
        b=chess.Board(root)
        hist=deque([tokenize_board(b)],maxlen=self.cfg.history)
        for u in moves:
            b.push_uci(u)
            hist.append(tokenize_board(b))
        tokens=get_historical_tokens(hist,self.cfg,0.,0.,0.,0.).unsqueeze(0)
        own=ELO[self.strength] if self.mode=='practice' else 2800
        opp=min(2600,own)
        logits,*_=self.net(tokens,torch.tensor([own]),torch.tensor([opp]))
        mask=get_legal_moves_mask(b,self.indices)
        p=logits[0].float().masked_fill(~mask,float('-inf')).softmax(-1)
        legal={u: self.indices[u if b.turn else mirror_move(u)] for u in sorted(m.uci() for m in b.legal_moves)}
        if set(legal.values())!=set(torch.where(mask)[0].tolist()): raise ValueError('incomplete legal support')
        inverse={i:u for u,i in legal.items()}
        top=[inverse[i] for i in torch.topk(p,k=min(8,len(legal)))[1].tolist()]
        return {u:float(p[i]) for u,i in legal.items()},top

    def _score(self, board):
        return self._neural(board.root().fen(),tuple(u.uci() for u in board.move_stack))

    def raw_probs(self, board):
        return dict(self._score(board)[0]) if not board.is_game_over() else {}

    def weights(self, board):
        """Actual review scores normalized (top eight) / actual stochastic practice mass."""
        practice=self.mode=='practice'
        if board.is_game_over(claim_draw=practice) or (practice and len(board.move_stack)>=300): return {}
        legal=sorted(m.uci() for m in board.legal_moves)
        if self.book and self.in_book(board):
            w=self._recorded(board)
            if self.mode=='study':
                best=max(w,key=lambda u:(w[u],u)); return {u:float(u==best) for u in legal}
        else:
            from bot.style import classical_score,tal_plan_score
            raw,top=self._score(board)
            if not self.style: return dict(raw)
            w={}
            for u in top:
                m=chess.Move.from_uci(u)
                try: st=classical_score(board,m)
                except Exception: st=0.
                try: plan=tal_plan_score(board,m)
                except Exception: plan=0.
                w[u]=(raw[u]+1e-9)*math.exp(1.2*(st+1.4*.35*plan))
        total=sum(w.values())
        if not math.isfinite(total) or total<=0: raise ValueError('invalid offline decision weights')
        return {u:w.get(u,0.)/total for u in legal}

    def probs(self, board):
        w=self.weights(board)
        if self.mode=='review' and w:
            best=min(w,key=lambda u:(-w[u],u)); return {u:float(u==best) for u in w}
        return w

    def choose(self, board, rng=None):
        w=self.weights(board)
        if not w:return None
        if self.mode=='review': return min(w,key=lambda u:(-w[u],u))
        is_book=self.book and self.in_book(board)
        if self.mode=='study' and is_book: return max(w,key=w.get)
        if rng is None: raise ValueError('offline sampling requires an explicit RNG')
        if is_book:
            original=self._recorded(board)
            return rng.choices(list(original),weights=list(original.values()))[0]
        if self.style:
            order=self._score(board)[1]
        else:
            order=list(w)
        available=[u for u in order if w[u]>0]
        x=rng.random()*sum(w[u] for u in available)
        acc=0.
        for u in available:
            acc+=w[u]
            if x<=acc:return u
        return available[-1]

    def __call__(self, board, rng=None):
        return self.choose(board,rng)

def load(checkpoint_path=None, threads=3, strength='master', mode='review', style=True, book=True):
    """Load exact digest-verified publisher asset, CPU FP32, no API or network."""
    from maia3.model_registry import resolve_model_spec
    from maia3.models import MAIA3Model
    if mode not in ('review','practice','study') or strength not in ELO or not 1<=threads<=8:
        raise ValueError('invalid offline policy configuration')
    runtime=json.loads(distribution('maia3').read_text('direct_url.json'))
    if runtime['vcs_info']['commit_id']!=CODE: raise ValueError('Maia3 inference commit mismatch')
    checkpoint=Path(checkpoint_path or os.environ.get("TAL_V6_CHECKPOINT") or CHECKPOINT)
    with checkpoint.open('rb') as src:
        if hashlib.file_digest(src,'sha256').hexdigest()!=SHA: raise ValueError('v6 checkpoint hash mismatch')
    torch.set_num_threads(threads)
    cfg=SimpleNamespace(**resolve_model_spec('maia3-79m').config)
    net=MAIA3Model(cfg)
    weights=torch.load(checkpoint,map_location='cpu',weights_only=True)
    state=weights.get('model_state_dict',weights)
    net.load_state_dict({k.replace('smolgen','gab'):v for k,v in state.items()},strict=True)
    net.eval()
    opening=json.loads((REPO/'book-tal.json').read_text())
    return Policy(net,cfg,opening,mode,strength,style,book)
