"""Historical book selection shared with the standalone JavaScript client."""
import math
from bot.book import key


def historical_choice(data, board, seed=None):
    if board.fullmove_number > 12:
        return None
    entries = data['white' if board.turn else 'black'].get(key(board),{})
    legal = {m.uci() for m in board.legal_moves}
    usable = {u:n for u,n in entries.items() if u in legal and isinstance(n,(int,float)) and math.isfinite(n) and n > 0}
    if not usable:
        return None
    cutoff = max(2,.12*max(usable.values()))
    options = sorted(u for u,n in usable.items() if n >= cutoff) or sorted(usable)
    text = board.root().fen()+'|'+' '.join(m.uci() for m in board.move_stack)+'|'+key(board)
    if seed is not None:
        text += '|'+str(seed)
    hashed = 2166136261
    for c in text:
        hashed = ((hashed^ord(c))*16777619)&0xffffffff
    weights = [usable[u]**.75 for u in options]
    point = ((hashed+.5)/4294967296)*sum(weights)
    for u,w in zip(options,weights,strict=True):
        point -= w
        if point <= 0:
            return u
    return options[-1]
