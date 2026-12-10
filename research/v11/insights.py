"""Reproducible completed-game Tal profile, inspired by public Insights metrics.

No proprietary accuracy formula, detector inference, or synthetic timing data.
Ratios are described as geometric proxies; sound sacrifices need adjudication.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import io
import json
from pathlib import Path
import zipfile

import chess
import chess.pgn
import numpy as np

from research.v10.fit_style import archive
from tal.protocol import game_id
from tal.v10_style import VALUES, king_pressure, phase


def observe(board, uci):
    move = chess.Move.from_uci(uci)
    if move not in board.legal_moves:
        raise ValueError('illegal move in profile')
    side = board.turn
    piece = board.piece_type_at(move.from_square)
    victim = chess.PAWN if board.is_en_passant(move) else board.piece_type_at(move.to_square)
    capture, check = board.is_capture(move), board.gives_check(move)
    before, _ = king_pressure(board, side)
    child = board.copy(stack=False)
    child.push(move)
    after, _ = king_pressure(child, side)
    previous = board.move_stack[-2] if len(board.move_stack) >= 2 else None
    value = VALUES[move.promotion or piece]
    exposed = any(m.to_square == move.to_square for m in child.generate_legal_captures())
    deficit = sum(VALUES[t]*(len(board.pieces(t, not side))-len(board.pieces(t, side)))
                  for t in (1, 2, 3, 4, 5))
    return {'capture': int(capture), 'check': int(check),
            'quiet': int(not capture and not check and not move.promotion),
            'quiet_pressure_gain_ge2': int(not capture and not check and after-before >= 2),
            'geometric_material_offer': int(exposed and value > VALUES.get(victim, 0)),
            'material_deficit_ge2_before_move': int(deficit >= 2-1e-8),
            'same_piece_followup': int(bool(previous and move.from_square == previous.to_square)),
            'immediate_own_move_reversal': int(bool(previous and move.from_square == previous.to_square
                                                  and move.to_square == previous.from_square)),
            'castle_kingside': int(board.is_kingside_castling(move)),
            'castle_queenside': int(board.is_queenside_castling(move)),
            **{'piece_'+chess.piece_name(t): int(piece == t) for t in chess.PIECE_TYPES}}


def grouped_report(groups, bootstraps=1000):
    out = {}
    for label, pergame in sorted(groups.items()):
        ids = sorted(pergame)
        metric_names = sorted(set().union(*(set(pergame[g]) for g in ids))-{'moves'})
        columns = ['moves', *metric_names]
        matrix = np.array([[pergame[g][m] for m in columns] for g in ids], dtype=float)
        total = matrix.sum(0)
        rng = np.random.default_rng(110010)
        # Bound bootstrap memory, including the full archive group.
        samples = np.concatenate([matrix[rng.integers(len(ids), size=(min(100, bootstraps-i), len(ids)))].sum(1)
                                  for i in range(0, bootstraps, 100)])
        out[label] = {'games': len(ids), 'moves': int(total[0]), 'metrics': {}}
        for i, name in enumerate(metric_names, 1):
            lo, hi = np.quantile(samples[:, i]/samples[:, 0], [.025, .975])
            out[label]['metrics'][name] = {'count': int(total[i]), 'rate': float(total[i]/total[0]),
                                          'game_bootstrap95': [float(lo), float(hi)]}
    return out


def profile(games, bootstraps=1000):
    groups = defaultdict(lambda: defaultdict(Counter))
    outcomes = Counter()
    for i, g in enumerate(games):
        gid = game_id(g)
        board = chess.Board()
        year = int(g['year']) if str(g['year']).isdigit() else 0
        period = '1957-1974' if 1957 <= year <= 1974 else 'other_years'
        outcomes[g['result']] += 1
        for u in g['moves']:
            if board.turn == g['tal']:
                ph = phase(board)
                values = observe(board, u)
                for label in ('all', 'phase:'+ph, 'color:'+('white' if g['tal'] else 'black'),
                              'result:'+g['result'], 'period:'+period):
                    c = groups[label][gid]
                    c['moves'] += 1
                    c.update(values)
            board.push_uci(u)
        if (i+1) % 200 == 0:
            print(json.dumps({'profile_games': i+1, 'total': len(games)}), flush=True)
    return {'outcomes': dict(outcomes), 'groups': grouped_report(groups, bootstraps)}


def archival_metadata(path):
    with zipfile.ZipFile(path) as z:
        text = '\n'.join(z.read(n).decode('latin-1') for n in z.namelist() if n.lower().endswith('.pgn'))
    controls, ecos = Counter(), Counter()
    stream = io.StringIO(text)
    headers = 0
    while (h := chess.pgn.read_headers(stream)) is not None:
        headers += 1
        controls[h.get('TimeControl', '<missing>')] += 1
        ecos[h.get('ECO', '<missing>')[:1]] += 1
    return {'raw_pgn_headers': headers, 'raw_time_control_headers': dict(controls),
            'raw_eco_families': dict(ecos), 'clock_annotations_present': '[%clk' in text or '[%emt' in text}


def paired_profile(paths, bootstraps=1000):
    groups = defaultdict(lambda: defaultdict(Counter))
    for path in paths:
        for line in path.read_text().splitlines():
            r = json.loads(line)
            board = chess.Board()
            for u in r['history']:
                board.push_uci(u)
            if board.fen() != r['fen']:
                raise ValueError('benchmark history/FEN mismatch')
            for label in ('actual', 'current', 'native'):
                if label not in r:
                    continue
                for group in (label+':all', label+':'+phase(board)):
                    c = groups[group][r['game']]
                    c['moves'] += 1
                    c.update(observe(board, r[label]))
    return grouped_report(groups, bootstraps)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--bootstraps', type=int, default=1000)
    args = parser.parse_args()
    if not 100 <= args.bootstraps <= 10000:
        parser.error('bootstraps must be 100..10000')
    (train, validation, test), skipped, sha = archive(args.archive)
    report = {'protocol': 'tal11-insights-v1', 'source': 'https://www.pgnmentor.com/players/Tal.zip',
              'archive_sha256': sha, 'skipped': skipped, 'metadata': archival_metadata(args.archive),
              'reference_partition': 'original train games only; descriptive and eligible for development',
              'profile': profile(train, args.bootstraps),
              'game_counts': {'train': len(train), 'validation': len(validation), 'test': len(test)},
              'v10_paired_120': paired_profile(sorted(Path('research/v10/behavior-v1').glob('decisions-*.jsonl')), args.bootstraps),
              'limits': ['Game-hash partitions were used in earlier research; upstream pretraining overlap is unknown.',
                         'Historical results are not calibrated ratings. Geometric offers are not sound-sacrifice labels.',
                         'Per-move rates depend on position mix; paired position comparisons are more informative than aggregate targets.',
                         'No validated Tal-per-mode clock reference; no fabricated times or accuracy/ACPL estimates.',
                         'No platform detector measurement and no undetectability inference.']}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps({'saved': str(args.output), 'games': report['game_counts'], 'metadata': report['metadata']}), flush=True)


if __name__ == '__main__':
    main()
