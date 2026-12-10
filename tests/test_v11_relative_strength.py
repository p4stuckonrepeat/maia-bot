import unittest

from research.v11.relative_strength import elo_offset, summarize


class RelativeStrengthTests(unittest.TestCase):
    def test_duplicate_pairs_cannot_inflate_the_sample_size(self):
        with self.assertRaises(ValueError):
            summarize([{'name': 'a'}, {'name': 'a'}], {})

    def test_pending_games_are_unknown_not_draws(self):
        r = summarize([{'name': 'a'}], {})
        self.assertEqual(r['score_completion_bounds'], [0., 1.])
        self.assertIsNone(r['relative_performance_elo'])
        self.assertFalse(r['gain_supported_on_this_suite'])

    def test_balanced_pairs_do_not_establish_a_gain(self):
        pairs = [{'name': str(i)} for i in range(8)]
        games = {str(i)+'-'+side: {'result': '1-0'} for i in range(8) for side in ('white', 'black')}
        r = summarize(pairs, games)
        self.assertEqual(r['relative_performance_elo'], 0.)
        self.assertFalse(r['gain_supported_on_this_suite'])

    def test_caps_prevent_a_point_estimate_from_ignoring_unfinished_games(self):
        r = summarize([{'name': 'a'}], {'a-white': {'result': '1-0'}, 'a-black': {'result': '*'}})
        self.assertEqual(r['score_completion_bounds'], [.5, 1.])
        self.assertIsNone(r['relative_performance_elo'])

    def test_conservative_pair_bound_can_recognize_an_extreme_complete_result(self):
        pairs = [{'name': str(i)} for i in range(8)]
        games = {str(i)+'-'+side: {'result': '1-0' if side == 'white' else '0-1'}
                 for i in range(8) for side in ('white', 'black')}
        r = summarize(pairs, games)
        self.assertTrue(r['gain_supported_on_this_suite'])
        self.assertEqual(r['relative_performance_elo'], '+inf')
        self.assertGreater(r['conservative_pair_score95'][0], .5)

    def test_score_conversion_is_relative_and_monotonic(self):
        self.assertEqual(elo_offset(.5), 0.)
        self.assertAlmostEqual(elo_offset(.75), 190.84850188786498)
        self.assertLess(elo_offset(.25), 0.)


if __name__ == '__main__':
    unittest.main()
