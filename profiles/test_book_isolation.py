"""Regression for switching personality in a single practice session."""
import unittest
from unittest.mock import patch
from uuid import uuid4

import chess

from profiles.difficulty import game_for


class BookIsolation(unittest.TestCase):
    def test_same_session_switch_and_exhaustion(self):
        session = uuid4()
        game = game_for(session, 1)
        start = chess.Board()
        outside = chess.Board("7k/8/8/8/4P3/8/1K6/8 w - - 0 1")
        key = start.fen().rsplit(" ", 2)[0]

        def sample(profile, board, seed):
            self.assertEqual(seed, game.seed)
            if board.fen() != start.fen():
                return {}
            return {key: {"tal": "e2e4", "hiraku": "d2d4"}[profile]}

        with patch("profiles.difficulty.sample_line", side_effect=sample) as sampler:
            self.assertEqual(game.opening("tal", start), "e2e4")
            self.assertEqual(game.opening("hiraku", start), "d2d4")
            self.assertEqual(game.opening("tal", start), "e2e4")
            self.assertIsNone(game.opening("tal", outside))
            self.assertIsNone(game.opening("tal", start))
            self.assertEqual(game.opening("hiraku", start), "d2d4")
            self.assertIs(game_for(session, 1), game)
        self.assertEqual(sampler.call_count, 3)


if __name__ == "__main__":
    unittest.main()
