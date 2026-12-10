"""Paired v10/v11 autonomous games, actual time-mode budgets, no engine opponent."""
import argparse
import hashlib
import json
from pathlib import Path
import time

import chess
import chess.pgn

from research.v6_independent.arena import OPENINGS
from tal.v10_policy import Tal10
from tal.v11_policy import Tal11, PROFILES


FAMILIES = ('sicilian_najdorf', 'french_advance')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--checkpoint', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--mode', choices=tuple(PROFILES), required=True)
    p.add_argument('--max-plies', type=int, default=100)
    args = p.parse_args()
    if not 60 <= args.max_plies <= 200:
        p.error('max-plies must be 60..200')
    args.output.mkdir(parents=True, exist_ok=True)
    from research.v6_independent.foundation_loader import load
    from chessds_dsc.predictor import PositionInput
    ref = load(args.checkpoint, 'dsc-150m', threads=2)
    summary = []
    openings = dict(OPENINGS)
    for family in FAMILIES:
        prefix = openings[family]
        # Older arena modules expose (name, SAN-string) pairs.
        if isinstance(prefix, dict):
            prefix = prefix.get('moves', prefix.get('san'))
        for side in chess.COLORS:
            suffix = family+'-'+('white' if side else 'black')
            path = args.output/(args.mode+'-'+suffix+'.json')
            if path.exists():
                result = json.loads(path.read_text())
                summary.append(result)
                continue
            b = chess.Board()
            for u in (prefix.split() if isinstance(prefix, str) else prefix):
                try:
                    b.push_uci(u)
                except ValueError:
                    b.push_san(u)
            prefix_len = len(b.move_stack)
            players = {side: Tal11(ref), not side: Tal10(ref)}
            seed = hashlib.sha256(('tal11-arena:'+args.mode+':'+suffix).encode()).hexdigest()[:32]
            rows, reason, result = [], 'ply_cap', '*'
            game = chess.pgn.Game.from_board(b)
            node = game.end()
            game.headers.update(Event='Tal v11 paired native arena', White='Tal v11' if side else 'Tal v10',
                                Black='Tal v10' if side else 'Tal v11', TimeControl='-', Mode=args.mode)
            started = time.monotonic()
            while len(b.move_stack) < args.max_plies:
                end = b.outcome(claim_draw=False)
                if end:
                    result, reason = end.result(), end.termination.name
                    break
                if b.can_claim_draw():
                    # Identical explicit arena draw rule for both participants;
                    # claims are not inferred merely from repeated positions.
                    context = args.mode if b.turn == side else 'classical'
                    pred = ref.net.predict_batch([PositionInput(b, time_control=context)])[0]
                    if pred.wdl.win+.5*pred.wdl.draw <= .5:
                        result, reason = '1/2-1/2', 'optional_draw_claim_native_value_le_half'
                        break
                model = players[b.turn]
                before = time.monotonic()
                u = model.select(b, args.mode, seed)
                m = chess.Move.from_uci(u)
                if m not in b.legal_moves:
                    raise ValueError('illegal arena choice')
                rows.append({'ply': len(b.move_stack), 'side': b.turn, 'v11': b.turn == side,
                             'fen': b.fen(), 'move': u, 'source': model.last_source,
                             'elapsed_ms': round((time.monotonic()-before)*1000, 3), 'stats': model.last_stats})
                b.push(m)
                node = node.add_variation(m)
                if len(rows) % 12 == 0:
                    print(json.dumps({'mode': args.mode, 'game': suffix, 'ply': len(b.move_stack),
                                      'elapsed_s': round(time.monotonic()-started)}), flush=True)
            end = b.outcome(claim_draw=False)
            if result == '*' and end:
                result, reason = end.result(), end.termination.name
            game.headers['Result'] = result
            text = str(game)+'\n\n'
            (args.output/(args.mode+'-'+suffix+'.pgn')).write_text(text)
            record = {'mode': args.mode, 'opening': family, 'v11_white': side, 'result': result,
                      'termination': reason, 'prefix_plies': prefix_len, 'plies': len(b.move_stack),
                      'elapsed_s': round(time.monotonic()-started, 3), 'decisions': rows,
                      'limits': 'Unrated v10 opponent; capped games unadjudicated; no Elo or detection claim.'}
            path.write_text(json.dumps(record, separators=(',', ':'))+'\n')
            summary.append(record)
            print(json.dumps({k: v for k, v in record.items() if k != 'decisions'}), flush=True)
    out = [{k: v for k, v in r.items() if k != 'decisions'} for r in summary]
    (args.output/(args.mode+'-summary.json')).write_text(json.dumps(out, indent=2)+'\n')


if __name__ == '__main__':
    main()
