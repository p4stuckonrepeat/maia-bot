import json
from pathlib import Path
import unittest

import chess

from research.v11.insights import observe, grouped_report


class ResearchTests(unittest.TestCase):
    def test_reference_counts_are_real_denominators(self):
        r = json.loads(Path('research/v11/insights-reference.json').read_text())
        all_moves = r['profile']['groups']['all']['moves']
        phases = [r['profile']['groups']['phase:'+p]['moves'] for p in ('opening', 'middle', 'ending')]
        self.assertEqual(sum(phases), all_moves)
        self.assertEqual(r['profile']['groups']['all']['games'], r['game_counts']['train'])
        self.assertEqual(sum(v['count'] for k, v in r['profile']['groups']['all']['metrics'].items()
                             if k.startswith('piece_')), all_moves)

    def test_metrics_preserve_board_and_identify_castling(self):
        b = chess.Board('r3k2r/ppp2ppp/2n5/8/8/2N5/PPP2PPP/R3K2R w KQkq - 0 15')
        original = b.fen(), list(b.move_stack)
        m = observe(b, 'e1g1')
        self.assertEqual(m['castle_kingside'], 1)
        self.assertEqual(m['castle_queenside'], 0)
        self.assertEqual(m['piece_king'], 1)
        self.assertEqual(original, (b.fen(), b.move_stack))

    def test_illegal_profile_move_is_rejected(self):
        with self.assertRaises(ValueError):
            observe(chess.Board(), 'a1a8')

    def test_bootstrap_samples_games_not_independent_moves(self):
        r = grouped_report({'all': {'game1': {'moves': 100, 'check': 100},
                                   'game2': {'moves': 1, 'check': 0}}}, 1000)['all']
        self.assertEqual(r['moves'], 101)
        self.assertEqual(r['games'], 2)
        self.assertAlmostEqual(r['metrics']['check']['rate'], 100/101)
        self.assertEqual(r['metrics']['check']['game_bootstrap95'], [0., 1.])

    def test_frozen_fixtures_are_disjoint_and_legal(self):
        from research.v11.benchmark import replay
        data = json.loads(Path('research/v11/experiment-v1/manifest.json').read_text())
        roles = {role: {r['game'] for r in data['fixtures'] if r['role'] == role}
                 for role in ('development', 'qualification')}
        self.assertFalse(roles['development'] & roles['qualification'])
        previous = json.loads(Path('research/v10/behavior-v1/manifest.json').read_text())
        self.assertFalse(set.union(*roles.values()) & {r['game'] for r in previous['fixtures']})
        for r in data['fixtures']:
            b = replay(r)
            self.assertIn(chess.Move.from_uci(r['actual']), b.legal_moves)


if __name__ == '__main__':
    unittest.main()
