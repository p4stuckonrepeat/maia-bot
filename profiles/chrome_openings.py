"""Frozen historical opening additions for the existing computer-only Chrome opt-in.

These are repertoire inputs; original profiles, clock/model logic and ordinary
legacy opening selection remain untouched. No caller-supplied books or ratings.
"""
import hashlib
import json
import math
from pathlib import Path

import chess


def load_tal(original):
    candidate = json.loads(Path(__file__).with_name('chrome-tal-book.json').read_text())
    base = original['book']
    if set(candidate) != set(base):
        raise ValueError('Tal Chrome overlap book must retain exactly original positions')
    for key, (count, choices) in candidate.items():
        board = chess.Board(key + ' 0 1')
        if (not board.is_valid() or ' '.join(board.fen().split()[:4]) != key
                or not isinstance(count, int) or count < 2 or not choices
                or not set(base[key][1]).issubset(choices)
                or any(not math.isfinite(w) or w <= 0 or not board.is_legal(chess.Move.from_uci(u))
                       for u, w in choices.items())):
            raise ValueError('Invalid Tal Chrome repertoire entry')
    return {'book': candidate}


def enabled(profile, control, base, increment, *, extension=False, practice=False):
    return extension and not practice and (profile, control, base, increment) in (
        ('tal','rapid',600,0), ('hiraku','bullet',60,0),
    )


def select_tal(original, candidate, board, moves, previous):
    # Full causal root; existing exact first/second-ply recovery is used only
    # for book lookup. No change to the caller's model history.
    from .players import repertoire, opening_history, opening_weights
    verified = opening_history(board)
    if verified.root().fen() != chess.STARTING_FEN:
        return None
    old = repertoire(original, verified)
    new = repertoire(candidate, verified)
    if old is None or new is None:
        return None
    # Preserve the original historical observation-count metadata.
    return old[0], opening_weights(verified, moves, new[1], previous)


def load_hikaru(original):
    # The frozen candidate module is imported only after players is loaded.
    from .chrome_hikaru_opening import modern_at
    from .chrome_hikaru_overlap import entries as load
    entries = load()
    for key, entry in entries.items():
        if key not in original['book'] or entry['witness']['source'] != 'mixed':
            raise ValueError('Hikaru Chrome overlap book cannot add new nodes')
        witness = entry['witness']
        board = chess.Board()
        for uci in witness['history']:
            board.push_uci(uci)
        digest = hashlib.sha256((chess.STARTING_FEN + ' ' + ' '.join(witness['history'])).encode()).hexdigest()
        if (' '.join(board.fen().split()[:4]) != key or not board.is_valid()
                or digest != witness['history_hash'] or board.ply() != witness['ply']
                or ('w' if board.turn else 'b') != witness['side']
                or modern_at(entries, board) is None
                or not entry['prob'] or any(not math.isfinite(w) or w <= 0 for w in entry['prob'].values())
                or abs(sum(entry['prob'].values()) - 1.) > 1e-8):
            raise ValueError('Invalid Hikaru Chrome repertoire entry')
    return entries


def select_hikaru(original, entries, board, moves, previous):
    from .players import opening_history, repertoire
    from .chrome_hikaru_overlap import choose_overlap
    verified = opening_history(board)
    if repertoire(original, verified) is None:
        return None
    selected = choose_overlap(original, verified, moves, personality='hiraku', mode='bullet',
                              base=60, increment=0, extension=True, practice=False, previous=previous)
    # Sparse new-to-book nodes remain offbook unless separately approved;
    # validated post-transform overlap mixing retains the old count metadata.
    if selected is not None and selected['source'] == 'mixed':
        return selected['count'], selected['weights']
    return None
