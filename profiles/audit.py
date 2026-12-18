"""Offline paired Tal/Hikaru audit on local completed standard PGNs."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from math import ceil
from pathlib import Path
import random
import re
from statistics import median
import unicodedata

import chess
import chess.pgn

from profiles.history import history_for_board, replay_position

PROFILES = ('tal', 'hiraku')
NAMES = {'tal': ('Mikhail Tal', 'Mihail Tal'), 'hiraku': ('Hikaru Nakamura', 'Hikaru')}
FINISHED = {'1-0', '0-1', '1/2-1/2'}


def name_key(name):
    folded = unicodedata.normalize('NFKD', name.casefold())
    normalized = ''.join(c for c in folded if not unicodedata.combining(c))
    return tuple(sorted(re.findall(r'[^\W_]+', normalized)))


def token(*parts):
    return hashlib.sha256('\x00'.join(map(str, parts)).encode()).hexdigest()


def fen_key(board):
    return board.fen().rsplit(' ', 2)[0]


def games(paths):
    for path in paths:
        with path.open(encoding='utf-8-sig', errors='replace') as stream:
            while (game := chess.pgn.read_game(stream)) is not None:
                if game.errors:
                    continue
                board = game.board()
                if (type(board) is not chess.Board or board.chess960
                        or board.fen() != chess.STARTING_FEN):
                    continue
                moves = tuple(game.mainline_moves())
                if moves:
                    yield game.headers, moves, token(*(m.uci() for m in moves))


def exclusions(paths):
    ids, positions = set(), set()
    for _, moves, game_id in games(paths):
        ids.add(game_id)
        board = chess.Board()
        positions.add(fen_key(board))
        for move in moves:
            board.push(move)
            positions.add(fen_key(board))
    return ids, positions


def panel(path, names, used_games, used_positions, seed, min_ply, game_limit, per_game, *, history=False):
    aliases = set(map(name_key, names))
    pool = []
    seen = set()
    for h, moves, game_id in games([path]):
        if h.get('Result') not in FINISHED or game_id in used_games or game_id in seen:
            continue
        colors = [color for color, key in ((chess.WHITE, 'White'), (chess.BLACK, 'Black'))
                  if name_key(h.get(key, '')) in aliases]
        if len(colors) == 1:
            seen.add(game_id)
            pool.append((game_id, colors[0], moves))
    selected, game_count = [], 0
    for game_id, color, moves in sorted(pool, key=lambda g: token(seed, g[0])):
        board, options = chess.Board(), {}
        for ply, move in enumerate(moves):
            if ply >= min_ply and board.turn == color and not board.is_game_over():
                key = fen_key(board)
                if key not in used_positions and key not in options:
                    legal = board.legal_moves.count()
                    pieces = (board.occupied & ~(board.pawns | board.kings)).bit_count()
                    phase = 'forced' if legal == 1 else ('sparse_endgame' if pieces <= 4 else 'other')
                    row = (board.fen(), move, game_id, ply, phase)
                    options[key] = row + (history_for_board(board),) if history else row
            board.push(move)
        picks = sorted(options, key=lambda k: token(seed, game_id, k))[:per_game]
        if picks:
            used_games.add(game_id)
            used_positions.update(picks)
            selected.extend(options[k] for k in picks)
            game_count += 1
            if game_count == game_limit:
                break
    return selected


def audit(picker, profile, samples, seed, *, mode=None, deterministic=False):
    for fen, played, game_id, ply, phase, *history in samples:
        board = replay_position(*history[0]) if history else chess.Board(fen)
        row = dict(reference_player=profile, human_played=played.uci(), game_id=game_id,
                   ply=ply, phase=phase, fen=fen, choices={})
        position_seed = int(token(seed, game_id, ply)[:16], 16)
        profiles = PROFILES if position_seed % 2 else tuple(reversed(PROFILES))
        for p in profiles:
            try:
                kwargs = {"rng": None if deterministic else random.Random(position_seed)}
                if mode is not None:
                    kwargs["mode"] = mode
                r = picker.pick(board.copy(), p, **kwargs)
                c = r.choice
                if c.move not in board.legal_moves or r.raw_move not in board.legal_moves:
                    raise ValueError('illegal move')
                row['choices'][p] = dict(final=c.move.uci(), raw_maia=r.raw_move.uci(),
                                        source=c.source, ms=round(r.elapsed_ms, 2),
                                        delta_cp=c.delta_cp,
                                        guard=getattr(r, 'guard_reason', None),
                                        search_calls=getattr(r, 'search_calls', None),
                                        own_top_roots_contains_human=played in r.shortlist)
            except Exception as exc:
                # Keep per-position failure counts without exposing exception bodies.
                row['choices'][p] = {'error': type(exc).__name__}
        yield row


def summarize(rows, own, seed):
    others = next(p for p in PROFILES if p != own)
    metrics, paired, per_game = {}, Counter(), defaultdict(list)
    for p in PROFILES:
        decisions = [(r, r['choices'][p]) for r in rows if 'error' not in r['choices'][p]]
        ms = sorted(c['ms'] for _, c in decisions)
        metrics[p] = dict(attempts=len(rows), successes=len(decisions),
                          errors=len(rows) - len(decisions),
                          selected_human=sum(c['final'] == r['human_played'] for r, c in decisions),
                          raw_maia_human=sum(c['raw_maia'] == r['human_played'] for r, c in decisions),
                          own_top_roots_contain_human=sum(c['own_top_roots_contains_human'] for _, c in decisions),
                          sources=dict(Counter(c['source'] for _, c in decisions)),
                          guard_counts=dict(Counter(c['guard'] or 'none' for _, c in decisions)),
                          search_calls=sum(c['search_calls'] or 0 for _, c in decisions),
                          median_ms=median(ms) if ms else None,
                          p95_ms=ms[ceil(.95 * len(ms)) - 1] if ms else None)
    for r in rows:
        a, b = (r['choices'][p] for p in (own, others))
        if 'error' in a or 'error' in b:
            continue
        paired['n'] += 1
        paired['different_final'] += a['final'] != b['final']
        paired['different_raw_maia'] += a['raw_maia'] != b['raw_maia']
        value = int(a['final'] == r['human_played']) - int(b['final'] == r['human_played'])
        per_game[r['game_id']].append(value)
    counts = [per_game[k] for k in sorted(per_game)]
    gap = confidence = None
    if counts:
        means = [sum(v) / len(v) for v in counts]
        gap = round(sum(means) / len(means), 4)
        if len(means) >= 10:
            rng = random.Random(seed)
            reps = sorted(sum(rng.choices(means, k=len(means))) / len(means) for _ in range(2000))
            confidence = [round(reps[i], 4) for i in (49, 1949)]
    return dict(reference_player=own, positions=len(rows),
                reference_games=len({r['game_id'] for r in rows}), per_profile=metrics,
                paired=dict(both_succeeded=paired['n'], different_final=paired['different_final'],
                            different_raw_maia=paired['different_raw_maia'], games=len(counts),
                            own_minus_other_game_weighted_match_rate=gap,
                            descriptive_game_bootstrap95=confidence))


def make_picker(backend, *, stockfish=None):
    if backend == 'maia-only':
        from profiles.practice import PracticeProfiles
        return PracticeProfiles()
    if backend == 'stockfish-review':
        from profiles.offline import OfflineProfiles
        return OfflineProfiles(stockfish=stockfish)
    raise ValueError(f'unknown backend: {backend}')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('tal_pgn', type=Path)
    p.add_argument('hikaru_pgn', type=Path)
    p.add_argument('--exclude-pgn', action='append', type=Path, default=[],
                   help='Known training/development PGN; exclude matching games and FENs')
    p.add_argument('--tal-name', action='append', default=[])
    p.add_argument('--hikaru-name', action='append', default=[])
    p.add_argument('--min-ply', type=int, default=16)
    p.add_argument('--games', type=int, default=30, help='Maximum reference games per player')
    p.add_argument('--positions-per-game', type=int, default=4)
    p.add_argument('--seed', type=int, default=42)
    p.add_argument('--backend', choices=('maia-only', 'stockfish-review'), default='maia-only')
    p.add_argument('--history', action='store_true', help='Feed the recorded last seven plies to Maia')
    p.add_argument('--mode', choices=('signature', 'raw', 'coached'),
                   help='Maia-only personality selection mode (default: signature)')
    p.add_argument('--deterministic', action='store_true', help='Compare top choices without sampling')
    p.add_argument('--stockfish', help='Executable path for the optional stockfish-review backend')
    p.add_argument('--rows', action='store_true', help='Include local per-position detail in JSON')
    a = p.parse_args()
    if min(a.games, a.positions_per_game) < 1 or a.min_ply < 0:
        p.error('games and positions-per-game must be positive; min-ply cannot be negative')
    if (a.stockfish and a.backend != 'stockfish-review') or ((a.history or a.mode) and a.backend != 'maia-only'):
        p.error('--stockfish requires stockfish-review; --history and --mode require maia-only')
    used_games, used_positions = exclusions(a.exclude_pgn)
    panels = {profile: panel(path, (*NAMES[profile], *aliases), used_games, used_positions,
                             a.seed, a.min_ply, a.games, a.positions_per_game, history=a.history)
              for profile, path, aliases in zip(PROFILES, (a.tal_pgn, a.hikaru_pgn),
                                                (a.tal_name, a.hikaru_name))}
    for profile, samples in panels.items():
        if not samples:
            p.error(f'no eligible reference positions for {profile}; check names, PGN and exclusions')
    with make_picker(a.backend, stockfish=a.stockfish) as picker:
        rows = {profile: list(audit(picker, profile, samples, a.seed, mode=a.mode, deterministic=a.deterministic))
                for profile, samples in panels.items()}
    report = dict(seed=a.seed, backend=a.backend, uses_history=a.history,
                  personality_mode=(a.mode or 'signature') if a.backend == 'maia-only' else None,
                  deterministic=a.deterministic, exclusions_supplied=len(a.exclude_pgn),
                  interpretation='Historical human moves are references, not engine best moves. '
                  'No independent holdout claim without complete training/development provenance. '
                  'This is not a rating, strength or production-latency measurement.',
                  summary={profile: dict(all=summarize(rs, profile, a.seed),
                                        discretionary=summarize([r for r in rs if r['phase'] != 'forced'], profile, a.seed),
                                        sparse_endgame=summarize([r for r in rs if r['phase'] == 'sparse_endgame'], profile, a.seed))
                           for profile, rs in rows.items()})
    if a.rows:
        report['positions'] = rows
    print(json.dumps(report, indent=2, allow_nan=False))
    if any(not report['summary'][p]['all']['paired']['both_succeeded'] for p in PROFILES):
        raise SystemExit(2)


if __name__ == '__main__':
    main()
