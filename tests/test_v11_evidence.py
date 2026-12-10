import json
from pathlib import Path
import tempfile
import unittest

import chess
import chess.pgn

from research.v11.finish import autonomous, historical_gate, verify_decisions


class EvidenceTests(unittest.TestCase):
    def test_illegal_probability_support_is_rejected(self):
        b = chess.Board()
        fixture = {'game': 'test', 'ply': 0, 'history': [], 'fen': b.fen(), 'actual': 'e2e4'}
        row = {**fixture, 'policies': {'v11': {'move': 'e2e4', 'probabilities': {'e2e4': 1.}}}}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'evidence.jsonl'
            path.write_text(json.dumps(row)+'\n')
            with self.assertRaises(ValueError):
                verify_decisions(path, [fixture])

    def test_match_gain_does_not_hide_worse_likelihood(self):
        base = {'nll': 1., 'exact': 4, 'sequences': {'3': {'exact': 2}, '5': {'exact': 1}},
                'by_phase': {'middle': {'positions': 10, 'exact': 4}}}
        candidate = {**base, 'exact': 5, 'nll': 1.01}
        report = {'metrics': {'v10': base, 'v11': candidate},
                  'paired': {'v11': {'nll_delta_game_bootstrap95': [-.02, .04]}}}
        gate = historical_gate(report, 'v11')
        self.assertFalse(gate['passed'])
        self.assertIn('NLL improvement below .005', gate['reasons'])

    def test_arena_winner_and_replay_are_checked(self):
        b = chess.Board()
        rows = []
        for u in ('f2f3', 'e7e5', 'g2g4', 'd8h4'):
            rows.append({'ply': len(b.move_stack), 'fen': b.fen(), 'move': u,
                         'v11': b.turn, 'elapsed_ms': 1., 'source': 'TEST'})
            b.push_uci(u)
        game = chess.pgn.Game.from_board(b)
        game.headers['Result'] = '0-1'
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'bullet-fools-white.json'
            record = {'mode': 'bullet', 'result': '0-1', 'v11_white': True, 'plies': 4, 'decisions': rows}
            path.write_text(json.dumps(record))
            path.with_suffix('.pgn').write_text(str(game)+'\n')
            report = autonomous(Path(d))
            self.assertEqual(report['modes']['bullet']['loss'], 1)
            self.assertEqual(report['modes']['bullet']['games'], 1)
            self.assertFalse(report['modes']['bullet']['complete'])
            record['plies'] = 5
            path.write_text(json.dumps(record))
            with self.assertRaises(ValueError):
                autonomous(Path(d))


if __name__ == '__main__':
    unittest.main()
