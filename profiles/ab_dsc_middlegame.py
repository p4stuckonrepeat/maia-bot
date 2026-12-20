"""Paired, engine-free DSC style audit. Does not fit parameters or play games."""

import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import date
import hashlib
import json
from math import ceil, fsum
from pathlib import Path
import random
from statistics import mean, median
from time import perf_counter
from unittest.mock import patch

import chess

from .audit import FINISHED, NAMES, fen_key, games, name_key, token
from .history import replay_position

TARGETS = (1800, 3200)
PROFILES = ('tal', 'hiraku')
MATERIAL = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
ZONE = {chess.QUEEN: 18, chess.ROOK: 12, chess.KNIGHT: 7, chess.BISHOP: 7}
MIN_PLY = 24
SEED = 'dsc-middlegame-v1'


@dataclass
class Row:
    game: str
    board: chess.Board
    played: str
    cohort: str
    played_date: str = ''
    time_control: str = ''


def zone(board, side):
    """Existing Hiraku 18/12/7 distance-weighted enemy-king proximity."""
    king = board.king(not side)
    return sum(weight * max(0, 3 - chess.square_distance(sq, king))
               for kind, weight in ZONE.items() for sq in board.pieces(kind, side))


def ring(board, side):
    squares = chess.BB_KING_ATTACKS[board.king(not side)] & ~board.occupied_co[side]
    units = covered = 0
    for sq in chess.scan_forward(squares):
        mask = board.attackers_mask(side, sq) & ~board.kings
        legal = 0
        for origin in chess.scan_forward(mask):
            if board.pin_mask(side, origin) & chess.BB_SQUARES[sq]:
                legal |= chess.BB_SQUARES[origin]
        if legal:
            units |= legal
            covered += 1
    return covered, units.bit_count()


def material(board, side):
    return sum(value * (len(board.pieces(kind, side)) - len(board.pieces(kind, not side)))
               for kind, value in MATERIAL.items())


def expected_features(board, uci):
    """Common short-horizon proxies; no external search and no strength claim.

    A material offer is an unrecovered immediate legal capture of the moved
    piece (including en passant), after allowing an immediate recapture.
    Pressure requires multiple attackers and persists after that capture.
    This conservative proxy misses indirect and longer historical sacrifices.
    """
    side = board.turn
    original = material(board, side)
    pre, _ = ring(board, side)
    step = chess.Move.from_uci(uci)
    child = board.copy(stack=False)
    child.push(step)
    post, _ = ring(child, side)
    zone_gain = zone(child, side) - zone(board, side)
    checking = child.is_check()
    targets = chess.BB_SQUARES[step.to_square]
    if child.ep_square is not None:
        targets |= chess.BB_SQUARES[child.ep_square]
    offer = sacrifice = 0.0
    for capture in list(child.generate_legal_captures(to_mask=targets)):
        child.push(capture)
        recovered = material(child, side)
        for recapture in list(child.generate_legal_captures(to_mask=chess.BB_SQUARES[capture.to_square])):
            child.push(recapture)
            recovered = max(recovered, material(child, side))
            child.pop()
        remaining, units = ring(child, side)
        debt = max(0, original - recovered)
        offer = max(offer, debt)
        if debt and units >= 2:
            sustain = max(0, min(post - pre, remaining - pre))
            if sustain:
                sacrifice = max(sacrifice, debt * (sustain + int(checking)))
        child.pop()
    return dict(sacrifice_margin=sacrifice, material_offer_pawns=offer, king_zone_delta=zone_gain)


def tal_rows(path):
    panel = json.loads(path.read_text())
    rows = []
    for datum in panel:
        board = replay_position(chess.STARTING_FEN, datum['history'].split())
        target = datum['played'][0]
        if board.fen() != chess.Board(datum['fen']).fen() or chess.Move.from_uci(target) not in board.legal_moves:
            raise ValueError(f'Invalid historical Tal fixture {datum["game"]}')
        rows.append(Row(str(datum['game']), board, target, datum['split']))
    if len(rows) != 100 or len({row.game for row in rows}) != 100:
        raise ValueError('Expected the exact 100-game repository Tal sacrifice panel')
    return rows


def date_in_scope(value):
    # The published Hikaru asset and late-December development sample predate
    # these cohorts. No matches from the exposed December 1–18 development window.
    return date(2026, 12, 19) <= value <= date(2026, 12, 20) or date(2026, 11, 16) <= value <= date(2026, 11, 30)


def hikaru_rows(paths, excluded_fens, limit=100):
    eligible, seen = [], set()
    known_names = set(map(name_key, NAMES['hiraku']))
    if not paths:
        return [], {}
    for header, moves, ident in games(paths):
        try:
            played_date = date.fromisoformat(header.get('UTCDate', header['Date']).replace('.', '-'))
        except (ValueError, KeyError):
            continue
        if not date_in_scope(played_date) or ident in seen or header.get('Result') not in FINISHED:
            continue
        if header.get('Variant', 'Standard') not in ('Standard', 'Chess') or header.get('SetUp') == '1':
            continue
        colors = [side for side, field in ((chess.WHITE, 'White'), (chess.BLACK, 'Black'))
                  if name_key(header.get(field, '')) in known_names]
        if len(colors) != 1:
            continue
        seen.add(ident)
        board, options = chess.Board(), []
        for ply, move in enumerate(moves):
            if board.is_game_over():
                break
            before = None
            if (ply >= MIN_PLY and board.turn == colors[0] and board.legal_moves.count() > 1 and
                    (board.occupied & ~(board.pawns | board.kings)).bit_count() >= 5 and
                    fen_key(board) not in excluded_fens):
                before = zone(board, board.turn)
            board.push(move)
            if before is not None and zone(board, colors[0]) > before:
                board.pop()
                options.append((token(SEED, ident, ply), board.copy(stack=7), move.uci()))
                board.push(move)
        if options:
            eligible.append((played_date.month != 12, token(SEED, ident), ident,
                             played_date.isoformat(), header.get('TimeControl', '?'), options))
    rows, selected_fens = [], set(excluded_fens)
    for _, _, ident, played_date, control, options in sorted(eligible, key=lambda a: a[:2]):
        for _, board, move in sorted(options, key=lambda a: a[0]):
            if fen_key(board) not in selected_fens:
                rows.append(Row(ident, board, move, 'new-archive-attack', played_date, control))
                selected_fens.add(fen_key(board))
                break
        if len(rows) >= limit:
            break
    return rows, {'eligible_games_before_fen_dedup': len(eligible), 'source_games_after_identity_date_filter': len(seen),
                  'dates': dict(Counter(row.played_date for row in rows)),
                  'original_time_controls': dict(Counter(row.time_control for row in rows)),
                  'selection': 'One position per game; legal historical move increases weighted zone, ply>=24, at least five non-pawn/non-king pieces, >1 legal move; deterministic hash selection; December preferred; no model predictions.'}


class ReadWeights:
    """Observe exactly what the production selector passes to random.choices."""

    def choices(self, population, weights, k):
        if k != 1 or self.distribution:
            raise RuntimeError('Expected the open-play single choice')
        total = fsum(weights)
        self.distribution = {uci: w / total for uci, w in zip(population, weights)}
        return [max(population, key=self.distribution.get)]

    def __init__(self):
        self.distribution = {}


def run_selector(choose, board, profile, logps, mode, control, k, prior=None, enabled=True):
    rng = ReadWeights()
    start = perf_counter()
    _, evidence, pool = choose(board, profile, logps, rng=rng, mode=mode, effective_k=k, time_control=control,
                               personality_prior=prior, prior_requested=prior is not None, style_enabled=enabled)
    elapsed = (perf_counter() - start) * 1000
    if not rng.distribution or list(rng.distribution) != list(pool):
        raise RuntimeError('Unexpected opening bypass or candidate shape in offline selector')
    return rng.distribution, elapsed, evidence


def tv(a, b):
    return .5 * fsum(abs(a.get(uci, 0) - b.get(uci, 0)) for uci in a.keys() | b.keys())


def aggregate(rows):
    if not rows:
        return None
    fields = rows[0]['metrics']
    n = len(rows)
    gains = {key: [row['metrics'][key] for row in rows] for key in fields}
    rng = random.Random(1837)
    indices = [rng.choices(range(n), k=n) for _ in range(2500)]
    limits = {}
    for key in ('tal_minus_hiraku_sacrifice', 'hiraku_minus_tal_zone'):
        values = gains[key]
        reps = sorted(fsum(values[i] for i in choices) / n for choices in indices)
        limits[key] = [reps[int(len(reps) * .025)], reps[int(len(reps) * .975) - 1]]
    latency = {}
    for profile in PROFILES:
        samples = sorted(row['warm_ms'][profile] for row in rows)
        latency[profile] = {'p50': median(samples), 'p95': samples[ceil(.95*n)-1],
                            'max': samples[-1]}
    return dict(positions=n, means={metric: mean(values) for metric, values in gains.items()},
                paired_game_bootstrap95=limits, warm_compute_ms=latency)


def summarize(rows, style_label):
    report = {}
    for target in TARGETS:
        at_target = [row for row in rows if row['target'] == target]
        key = str(target)
        report[key] = {'all': aggregate(at_target),
                       'ply_24_plus': aggregate([row for row in at_target if row['ply'] >= MIN_PLY]),
                       'ply_24_plus_multi_candidate': aggregate([row for row in at_target
                                                                 if row['ply'] >= MIN_PLY and row['metrics']['multi_candidate']]),
                       'reconstructed_validation': aggregate([row for row in at_target if row['cohort'] == 'validation'])}
    return {'style_arm': style_label, 'panels': report}


def audit(cohorts, dsc_model, *, maia=None, mode='raw'):
    from .dsc_native import base_k, choose

    control = 'bullet' if mode == 'raw' else 'rapid'
    bucket = {name: [] for name in cohorts}
    with patch('subprocess.Popen', side_effect=AssertionError('No engine subprocess')), \
            patch('urllib.request.urlopen', side_effect=AssertionError('No model download during audit')):
        for target in TARGETS:
            if maia is not None:
                # Avoid reporting the second setting as cheap merely because
                # the same positions were cached during the first.
                maia.policy.logits.cache_clear()
            for name, examples in cohorts.items():
                for example in examples:
                    board = example.board.copy(stack=7)
                    features = {}
                    start = perf_counter()
                    logps = dsc_model.predict(board, time_control=control, mover_elo=target).log_priors
                    dsc_ms = (perf_counter() - start) * 1000
                    baseline, styled, elapsed, stats, evidence = {}, {}, {}, {}, {}
                    for profile in PROFILES:
                        baseline[profile], _, _ = run_selector(choose, board, profile, logps, mode, control,
                                                              base_k(target), enabled=False)
                        styled[profile], pick_ms, evidence[profile] = run_selector(
                            choose, board, profile, logps, mode, control, base_k(target), prior=maia)
                        if set(styled[profile]) != set(baseline[profile]):
                            raise ValueError('Style changed the unstyled K candidate pool')
                        elapsed[profile] = dsc_ms + pick_ms
                        for move in styled[profile]:
                            if move not in features:
                                features[move] = expected_features(board, move)
                        stats[profile] = {}
                        for label, dist in (('base', baseline[profile]), ('styled', styled[profile])):
                            for key in ('sacrifice_margin', 'material_offer_pawns', 'king_zone_delta'):
                                stats[profile][label+'_'+key] = fsum(p * features[move][key] for move, p in dist.items())
                            stats[profile][label+'_historical_probability'] = dist.get(example.played, 0.0)
                    a, b = styled['tal'], styled['hiraku']
                    a0, b0 = baseline['tal'], baseline['hiraku']
                    t, h = stats['tal'], stats['hiraku']
                    metrics = {'profile_tv': tv(a, b), 'unmodified_profile_tv': tv(a0, b0),
                               'tal_vs_unmodified_tv': tv(a, a0), 'hiraku_vs_unmodified_tv': tv(b, b0),
                               'different_top': int(max(a, key=a.get) != max(b, key=b.get)),
                               'multi_candidate': int(max(len(a), len(b)) > 1),
                               'tal_minus_hiraku_sacrifice': t['styled_sacrifice_margin'] - h['styled_sacrifice_margin'],
                               'hiraku_minus_tal_zone': h['styled_king_zone_delta'] - t['styled_king_zone_delta']}
                    for profile, values in stats.items():
                        metrics.update({profile+'_'+key: val for key, val in values.items()})
                    bucket[name].append(dict(target=target, cohort=example.cohort, ply=board.ply(),
                                             warm_ms=elapsed, metrics=metrics))
    return {name: summarize(rows, 'DSC + bounded features' + (' + supplied Maia priors' if maia else ''))
            for name, rows in bucket.items()}


def digest_file(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def describe(rows):
    return {'positions': len(rows), 'ply_24_plus': sum(row.board.ply() >= MIN_PLY for row in rows),
            'cohorts': dict(Counter(row.cohort for row in rows)),
            'selection_digest': token(*(f'{row.game}:{row.board.ply()}:{row.played}' for row in rows))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tal-panel', type=Path, default=Path('tal/fidelity-100.json'))
    parser.add_argument('--hiraku-pgn', action='append', type=Path, default=[])
    parser.add_argument('--model-dir', type=Path)
    parser.add_argument('--maia', action='store_true', help='Use locally packed Tal/Hikaru weights via MODEL_DIR for a separate arm')
    parser.add_argument('--mode', choices=('raw', 'signature'), default='raw')
    parser.add_argument('--threads', type=int, default=1)
    parser.add_argument('--select-only', action='store_true')
    parser.add_argument('--assert-different', action='store_true',
                        help='Fail if all strict Tal boards have identical odds at either target')
    args = parser.parse_args()
    if args.select_only and args.assert_different:
        parser.error('--assert-different requires running the model')
    tal = tal_rows(args.tal_panel)
    hiraku, scope = hikaru_rows(args.hiraku_pgn, {fen_key(row.board) for row in tal})
    report = {'sources': {str(p): digest_file(p) for p in (args.tal_panel, *args.hiraku_pgn)},
              'tal': describe(tal), 'hiraku': describe(hiraku) | scope,
              'limits': [
                  'All 100 Tal examples are exposed development records (79 train/21 reconstructed validation).',
                  'Hiraku archive panel is new, not an earlier frozen 100. Its game dates follow the released weights and avoid the known December development window.',
                  'One decision per game. Confidence intervals resample paired game rows, not independent moves.',
                  'Sacrifice margin is a conservative immediate-capture sustained-pressure proxy, not a proof of a sound sacrifice.',
                  'K-value and target are not centipawns or measured Elo; no online-game, iPhone, or Fly latency inferred.',
                  'Warm computation sums measured DSC forward, optional Maia prior and selector; excludes serialization/network/cold start.',
              ]}
    if not args.select_only:
        import torch
        from .dsc_policy import DSCPolicy

        if args.threads < 1:
            parser.error('--threads must be positive')
        torch.set_num_threads(args.threads)
        torch.set_num_interop_threads(1)
        dsc = DSCPolicy(args.model_dir)
        maia = None
        if args.maia:
            from .dsc_maia_prior import MaiaPrior
            maia = MaiaPrior()

        # Materialize both models before timing. A warm start position is never
        # in either scored panel, so these rows do not reuse inference results.
        warm = chess.Board()
        dsc.predict(warm, time_control='bullet')
        if maia is not None:
            for profile in PROFILES:
                maia.predict(warm, profile=profile, time_control='bullet')
        report['mode'] = args.mode
        report['threads'] = args.threads
        report['results'] = audit({'tal': tal, 'hiraku': hiraku}, dsc, maia=maia, mode=args.mode)
    if args.assert_different:
        panels = report['results']['tal']['panels']
        differences = {target: panels[str(target)]['ply_24_plus']['means']['profile_tv']
                       for target in TARGETS}
        report['out_of_book_profile_odds_nonidentical'] = {
            str(target): tv_value > 1e-12 for target, tv_value in differences.items()
        }
    print(json.dumps(report, allow_nan=False, indent=2))
    if args.assert_different and not all(report['out_of_book_profile_odds_nonidentical'].values()):
        raise SystemExit(2)


if __name__ == '__main__':
    main()
