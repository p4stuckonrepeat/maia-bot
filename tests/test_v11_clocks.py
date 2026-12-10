import json
from pathlib import Path
import unittest
import time
from unittest.mock import patch

import chess

from research.v11.clock_arena import Clocks, flag_result, play
from research.v11.benchmark import replay


def silent_worker(pipe, _checkpoint, _mode):
    pipe.send({'ready': True})
    pipe.recv()
    time.sleep(5)


class ClockTests(unittest.TestCase):
    def test_hung_inference_is_stopped_by_parent_clock(self):
        with patch('research.v11.clock_arena.CONTROLS', {'bullet': (.02, 0.)}):
            record, _ = play(None, 'bullet', True, 1., _worker_target=silent_worker)
        self.assertEqual(record['termination'], 'flag_fall')
        self.assertEqual(record['result'], '0-1')
        self.assertEqual(record['plies'], 0)
        self.assertLess(record['elapsed_s'], 2.)
        self.assertIsNone(record['error'])

    def test_increment_cannot_rescue_a_flagged_move(self):
        c = Clocks(1., 10.)
        self.assertFalse(c.charge(True, 1.))
        self.assertEqual(c.remaining[True], 0.)
        self.assertEqual(c.remaining[False], 1.)

    def test_elapsed_time_and_increment_apply_to_the_moving_side(self):
        c = Clocks(60., 2.)
        self.assertTrue(c.charge(False, 3.))
        self.assertEqual(c.remaining[False], 59.)
        self.assertEqual(c.remaining[True], 60.)
        with self.assertRaises(ValueError):
            c.charge(True, float('nan'))

    def test_timeout_material_draw_and_win(self):
        bare_opponent = chess.Board('7k/8/8/8/8/8/6RK/8 w - - 0 1')
        self.assertEqual(flag_result(bare_opponent, True), '1/2-1/2')
        self.assertEqual(flag_result(chess.Board(), True), '0-1')
        self.assertEqual(flag_result(chess.Board(), False), '1-0')

    def test_mode_holdout_excludes_train_reference_and_prior_evaluation_games(self):
        r = json.loads(Path('research/v11/mode-holdout-v1/manifest.json').read_text())
        forbidden = set()
        reference = json.loads(Path('research/v11/event-mode-reference.json').read_text())
        forbidden.update(g for ids in reference['games'].values() for g in ids)
        for path in ('research/v10/behavior-v1/manifest.json', 'research/v11/experiment-v1/manifest.json',
                     'research/v11/neural-qualification-v1/manifest.json'):
            forbidden.update(p['game'] for p in json.loads(Path(path).read_text())['fixtures'])
        self.assertFalse(forbidden & {p['game'] for p in r['fixtures']})
        for p in r['fixtures']:
            self.assertIn(chess.Move.from_uci(p['actual']), replay(p).legal_moves)


if __name__ == '__main__':
    unittest.main()
