import random
import unittest

from calibration.selfplay import pick


class Selector(unittest.TestCase):
    def setUp(self):
        self.params = dict(k=[40, 100, 150], temperature=[.5, 1, 2], second=0)
        self.scores = {"a": 0, "b": -90, "c": -130}
        self.dist = {"a": .1, "b": .2, "c": .7}

    def draws(self, stage, clock=90):
        rng = random.Random(42)
        return [pick(self.dist, self.scores, self.params, stage, clock, rng)
                for _ in range(500)]

    def test_phase_and_clock(self):
        self.assertEqual(set(self.draws("opening")), {"a"})
        self.assertEqual(set(self.draws("opening", 29)), {"a", "b"})
        self.assertEqual(set(self.draws("middlegame")), {"a", "b"})
        self.assertEqual(set(self.draws("endgame")), {"a", "b", "c"})

    def test_second_inside_threshold(self):
        self.params["second"] = 1
        self.assertEqual(set(self.draws("opening")), {"a"})
        self.assertEqual(set(self.draws("endgame")), {"b"})

    def test_temperature(self):
        normal = self.draws("middlegame").count("a")
        self.params["temperature"][1] = .25
        self.assertLess(self.draws("middlegame").count("a"), normal)
