import unittest

import chess

from profiles.hikaru_style import hikaru_bonus
from profiles.tal_style import tal_bonus


def line(*moves):
    return tuple(map(chess.Move.from_uci, moves))


class Personalities(unittest.TestCase):
    def test_tal_quiet_coordination_survives_reply(self):
        board = chess.Board("6k1/5ppp/p7/8/8/R7/2B2PPP/6K1 w - - 0 1")
        before = board.fen()
        attacking = line("a3g3", "a6a5")
        self.assertGreater(tal_bonus(board, attacking, 20),
                           tal_bonus(board, line("a3a4", "a6a5"), 20))
        self.assertEqual(tal_bonus(board, attacking, -91), 0)
        self.assertEqual(board.fen(), before)

    def test_tal_ignores_gratuitous_check_and_sees_indirect_sacrifice(self):
        queen = chess.Board("4k3/8/8/8/8/8/3Q4/6K1 w - - 0 1")
        self.assertTrue(queen.gives_check(line("d2e2")[0]))
        self.assertEqual(tal_bonus(queen, line("d2e2", "e8d8"), 20), 0)
        board = chess.Board("6k1/5ppp/1p6/N7/8/R7/2B2PPP/6K1 w - - 0 1")
        self.assertGreater(tal_bonus(board, line("a3g3", "b6a5", "f2f3"), 20),
                           tal_bonus(board, line("a3g3", "b6a5"), 20))

    def test_hikaru_true_fork_and_refuted_lookalike(self):
        fork = chess.Board("r3k3/8/8/3N4/8/8/8/4K3 w - - 0 1")
        false = chess.Board("r3k3/1r6/8/3N4/8/8/8/4K3 w - - 0 1")
        move = line("d5c7")
        self.assertGreater(hikaru_bonus(fork, move, 0), .3)
        self.assertLessEqual(hikaru_bonus(false, move, 0), 0)

    def test_hikaru_defends_attacked_rook(self):
        board = chess.Board("6k1/1q6/8/8/4R3/8/8/5NK1 w - - 0 1")
        self.assertGreater(hikaru_bonus(board, line("f1d2"), 0),
                           hikaru_bonus(board, line("f1h2"), 0))

    def test_hikaru_endgame_for_both_sides(self):
        board = chess.Board("7k/8/8/8/4P3/8/1K6/8 w - - 0 1")
        for pos, forwards, sideways in ((board, "b2c3", "b2a2"),
                                       (board.mirror(), "b7c6", "b7a7")):
            self.assertGreater(hikaru_bonus(pos, line(forwards), 100),
                               hikaru_bonus(pos, line(sideways), 100))
