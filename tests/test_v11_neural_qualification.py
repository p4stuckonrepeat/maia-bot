import json
from collections import Counter
from pathlib import Path
import unittest

import chess

from research.v11.benchmark import replay
from research.v11.qualify_neural import fingerprint


class QualificationTests(unittest.TestCase):
    def test_new_neural_suite_excludes_all_previously_evaluated_games(self):
        r = json.loads(Path('research/v11/neural-qualification-v1/manifest.json').read_text())
        fixtures = r['fixtures']
        old = set()
        for path in ('research/v10/behavior-v1/manifest.json', 'research/v11/experiment-v1/manifest.json'):
            old.update(p['game'] for p in json.loads(Path(path).read_text())['fixtures'])
        self.assertFalse(old & {p['game'] for p in fixtures})
        self.assertEqual(len(fixtures), 180)
        self.assertEqual(set(Counter(p['game'] for p in fixtures).values()), {6})
        self.assertEqual(Counter(p['side'] for p in fixtures), {False: 90, True: 90})
        for p in fixtures:
            self.assertIn(chess.Move.from_uci(p['actual']), replay(p).legal_moves)

    def test_training_identity_binds_order_and_actual_labels(self):
        rows = [{'game': 'a', 'ply': 10, 'actual': 'e2e4'}, {'game': 'b', 'ply': 20, 'actual': 'd2d4'}]
        original = fingerprint(rows)
        self.assertNotEqual(original, fingerprint(rows[::-1]))
        rows[0]['actual'] = 'g1f3'
        self.assertNotEqual(original, fingerprint(rows))


if __name__ == '__main__':
    unittest.main()
