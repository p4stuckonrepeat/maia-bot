import unittest

import chess

from research.v11.insights import observe
from research.v11.style_diagnostics import summarize


class StyleTests(unittest.TestCase):
    def test_identical_moves_have_zero_paired_style_distance(self):
        b = chess.Board()
        actual = observe(b, 'e2e4')
        rows = [{'game': 'a', 'phase': 'opening', 'actual': 'e2e4',
                 'actual_features': actual, 'features': {'policy': actual},
                 'policies': {'policy': {'move': 'e2e4', 'stats': {}}}}]
        report = summarize(rows, 'policy')
        self.assertEqual(report['all']['piece_distribution_total_variation'], 0.)
        self.assertTrue(all(v['paired_rate_delta'] == 0. for v in report['all']['metrics'].values()))
        self.assertEqual(report['candidate_coverage']['missed_historical_moves'], 0)

    def test_unscored_actual_move_is_reported_without_claiming_total_exclusion(self):
        b = chess.Board()
        rows = [{'game': 'a', 'phase': 'opening', 'actual': 'e2e4',
                 'actual_features': observe(b, 'e2e4'),
                 'features': {'policy': observe(b, 'g1f3')},
                 'policies': {'policy': {'move': 'g1f3', 'stats': {'root_scores': {'g1f3': .5}}}}}]
        r = summarize(rows, 'policy')
        self.assertEqual(r['candidate_coverage']['actual_move_not_in_scored_roots'], 1)
        self.assertEqual(r['all']['piece_distribution_total_variation'], 1.)
        self.assertEqual(r['all']['metrics']['quiet']['paired_rate_delta'], 0.)


if __name__ == '__main__':
    unittest.main()
