"""Replay a recorded tactical failure with frozen neural probabilities.

This is a development regression, not another match or an Elo measurement.
No checkpoint, external engine, training or platform access is required.
"""
import hashlib
import json
import math
from pathlib import Path
import statistics
import time

import chess

from tal.v11_tactics import Budget, LIMITS, forced_mate_two, guard, pushed


def main():
    folder = Path(__file__).parent / 'strength-fix-v1'
    fixture_path = folder / 'fixture.json'
    fixture = json.loads(fixture_path.read_text())
    source = Path(fixture['source_game'])
    if hashlib.sha256(source.read_bytes()).hexdigest() != fixture['source_sha256']:
        raise ValueError('recorded game identity mismatch')
    board = chess.Board(fixture['root_fen'])
    for u in fixture['history']:
        board.push_uci(u)
    if board.fen() != fixture['fen']:
        raise ValueError('history/FEN mismatch')
    recorded = next(d for d in json.loads(source.read_text())['decisions']
                    if d['ply'] == len(board.move_stack))
    if (recorded['fen'] != board.fen() or recorded['move'] != 'a5b4' or
            recorded['policy'] != 'mode_context'):
        raise ValueError('fixture no longer identifies the recorded candidate decision')
    p = fixture['native_distribution']
    if (set(p) != {m.uci() for m in board.legal_moves} or
            any(not math.isfinite(v) or not 0 <= v <= 1 for v in p.values()) or
            abs(sum(p.values())-1) > 2e-6):
        raise ValueError('invalid frozen native distribution')
    before = min(fixture['before_distribution'],
                 key=lambda u: (-fixture['before_distribution'][u], u))
    samples = []
    for _ in range(10):
        started = time.monotonic()
        after, proof = guard(board, p, 'bullet')
        elapsed = 1000*(time.monotonic()-started)
        move = min(after, key=lambda u: (-after[u], u))
        samples.append({'move': move, 'elapsed_ms': elapsed, 'proof': proof})
    replacement = 'a5a6'
    threat = forced_mate_two(pushed(board, chess.Move.from_uci(before)), Budget(50000, 1.))
    if threat is None:
        raise ValueError('recorded failure no longer has the asserted proof')
    # Validate the complete mating tree independently of the guard's node cap.
    c = pushed(pushed(board, chess.Move.from_uci(before)), chess.Move.from_uci(threat['first']))
    if {r['opponent'] for r in threat['defenses']} != {m.uci() for m in c.legal_moves}:
        raise ValueError('incomplete defense tree')
    for row in threat['defenses']:
        end = pushed(pushed(c, chess.Move.from_uci(row['opponent'])), chess.Move.from_uci(row['mate']))
        if not end.is_checkmate():
            raise ValueError('invalid mating continuation')
    if forced_mate_two(pushed(board, chess.Move.from_uci(replacement)), Budget(50000, 1.)) is not None:
        raise ValueError('replacement still permits the tested mate class')
    report = {
        'protocol': 'tal11-strength-fix-development-v1',
        'baseline_commit': fixture['source_commit'],
        'fixture_sha256': hashlib.sha256(fixture_path.read_bytes()).hexdigest(),
        'tactics_sha256': hashlib.sha256(Path('tal/v11_tactics.py').read_bytes()).hexdigest(),
        'bullet_limits': {'nodes': LIMITS['bullet'][0], 'soft_seconds': LIMITS['bullet'][1],
                          'roots': LIMITS['bullet'][2]},
        'before': before, 'replacement': replacement,
        'old_choice_forced_mating_tree': threat,
        'replacement_escapes_checking_mate_in_two': True,
        'corrected_replays': sum(s['move'] == replacement for s in samples),
        'replays': len(samples),
        'median_guard_ms': statistics.median(s['elapsed_ms'] for s in samples),
        'max_guard_ms': max(s['elapsed_ms'] for s in samples),
        'samples': samples,
        'limits': [
            'Post-hoc development regression using one recorded loss, not an unseen strength evaluation.',
            'Frozen probabilities from the original neural evaluation are replayed; no new model inference.',
            'Replacement escapes checking mate-in-two, not every possible loss or longer threat.',
            'Real wall-clock budgets may stop earlier on a busy machine; only complete proofs affect choices.',
            'No Elo, exact historical identity or detector-evasion conclusion follows.'
        ]
    }
    (folder / 'replay.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps({k: v for k, v in report.items() if k != 'samples'}, indent=2))


if __name__ == '__main__':
    main()
