"""Tal fast-mode reference from explicit PGN event labels, with honest limits."""
from collections import Counter, defaultdict
import io
import json
from pathlib import Path
import re
import zipfile

import chess.pgn

from research.v10.fit_style import archive
from research.v11.insights import profile
from tal.protocol import game_id


def main():
    source = Path('research/v11/assets/Tal.zip')
    (train, _validation, _test), _, digest = archive(source)
    byid = {game_id(g): g for g in train}
    with zipfile.ZipFile(source) as z:
        text = '\n'.join(z.read(n).decode('latin-1') for n in z.namelist() if n.lower().endswith('.pgn'))
    stream, cohorts, events, seen = io.StringIO(text), defaultdict(list), Counter(), set()
    while True:
        start = stream.tell()
        headers = chess.pgn.read_headers(stream)
        if headers is None:
            break
        event = headers.get('Event', '')
        match = re.search(r'\b(blitz|rapid|bullet)\b', event, re.I)
        if not match:
            continue
        mode = match.group(1).lower()
        events[event] += 1
        stream.seek(start)
        g = chess.pgn.read_game(stream)
        side = next((c for c, name in ((True, 'White'), (False, 'Black'))
                     if g.headers.get(name, '').split(',')[0].strip().lower() == 'tal'), None)
        if side is None or g.errors:
            continue
        item = {'moves': [m.uci() for m in g.mainline_moves()], 'tal': side,
                'result': g.headers['Result'], 'year': g.headers.get('Date', '?')[:4]}
        gid = game_id(item)
        if gid in byid and gid not in seen:
            cohorts[mode].append(byid[gid])
            seen.add(gid)
    report = {'protocol': 'tal11-event-labeled-modes-v1', 'archive_sha256': digest,
              'raw_event_counts': dict(events),
              'cohort_rule': 'Explicit blitz/rapid/bullet word in Event; accepted original training games only, deduplicated.',
              'profiles': {m: profile(games) for m, games in sorted(cohorts.items())},
              'games': {m: [game_id(g) for g in games] for m, games in sorted(cohorts.items())},
              'limits': ['Event labels identify historical event categories, not exact clock controls or modern platform rating pools.',
                         'Clock annotations remain absent; no invented thinking-time or Bullet reference.',
                         'Small descriptive training cohorts, not an independent neural qualification or strength estimate.',
                         'Current neural run explicitly uses classical context for all samples; this finding was made after its launch. Do not silently relabel its results.']}
    out = Path('research/v11/event-mode-reference.json')
    out.write_text(json.dumps(report, indent=2)+'\n')
    lines = ['# Tal reference by event-labeled mode', '',
             'Only accepted, unique original training games enter these descriptive profiles.', '',
             '| Historical event category | Training games | Tal moves | Quiet | Check | Capture |',
             '|---|---:|---:|---:|---:|---:|']
    for mode, data in report['profiles'].items():
        group = data['groups']['all']
        rates = group['metrics']
        lines.append(f"| {mode} | {group['games']} | {group['moves']} | {100*rates['quiet']['rate']:.2f}% | {100*rates['check']['rate']:.2f}% | {100*rates['capture']['rate']:.2f}% |")
    lines += ['', '## Source event counts, before training-partition exclusions', '']
    lines += [f'- {name}: {n} games.' for name, n in sorted(events.items())]
    lines += ['', '## Limits', '']+[f'- {s}' for s in report['limits']]+['',
        'Per-phase, per-piece and career-period metrics, counts, game-bootstrap intervals and exact game IDs are in event-mode-reference.json.',
        'These are reference observations, never a quota for checking, sacrificing or intentionally making mistakes.', '']
    out.with_suffix('.md').write_text('\n'.join(lines))
    print(json.dumps({'raw_events': dict(events), 'training_games': {m: len(g) for m, g in cohorts.items()}}))


if __name__ == '__main__':
    main()
