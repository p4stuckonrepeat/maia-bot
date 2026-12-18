import unittest

import chess

from profiles.hikaru_style import hikaru_bonus
from profiles.tal_style import tal_native_bonus

move = chess.Move.from_uci


class NativeStyle(unittest.TestCase):
    def test_tal_quiet_coordination_not_solo_check(self):
        board = chess.Board('6k1/5ppp/p7/8/8/R7/2B2PPP/6K1 w - - 0 1')
        self.assertGreater(tal_native_bonus(board, move('a3g3')), tal_native_bonus(board, move('a3a4')))
        queen = chess.Board('4k3/8/8/8/8/8/3Q4/6K1 w - - 0 1')
        self.assertTrue(queen.gives_check(move('d2e2')))
        self.assertEqual(tal_native_bonus(queen, move('d2e2')), 0)

    def test_tal_can_reward_a_plausible_offer(self):
        board = chess.Board('6k1/5ppp/p7/6N1/7Q/6R1/2B2PPP/6K1 w - - 0 1')
        self.assertGreater(tal_native_bonus(board, move('g5f7')), .26)

    def test_hikaru_fork_without_centipawns(self):
        fork = chess.Board('r3k3/8/8/3N4/8/8/8/4K3 w - - 0 1')
        false = chess.Board('r3k3/1r6/8/3N4/8/8/8/4K3 w - - 0 1')
        self.assertGreater(hikaru_bonus(fork, (move('d5c7'),)), .3)
        self.assertLessEqual(hikaru_bonus(false, (move('d5c7'),)), 0)

    def test_hikaru_real_endgame_targets_in_both_colors(self):
        a = chess.Board('7k/8/8/8/3p4/8/P3K3/8 w - - 0 1')
        b = chess.Board('7k/7p/PK6/8/8/8/8/8 w - - 0 1')
        for pos, good, other in ((a, 'e2d3', 'e2f2'), (b, 'a6a7', 'b6c5')):
            m = move(good)
            score = hikaru_bonus(pos, (m,))
            self.assertGreater(score, hikaru_bonus(pos, (move(other),)))
            mirror = chess.Move(chess.square_mirror(m.from_square), chess.square_mirror(m.to_square))
            self.assertAlmostEqual(score, hikaru_bonus(pos.mirror(), (mirror,)))

    def test_hikaru_values_unpinning_a_real_defender(self):
        b = chess.Board('3r2k1/1q6/8/8/4R3/8/P2N4/3K4 w - - 0 1')
        self.assertGreater(hikaru_bonus(b, (move('d1e1'),)) - hikaru_bonus(b, (move('a2a3'),)), .30)

    def test_coached_tal_no_attack_bonus_for_off_square_queen_drop(self):
        b = chess.Board('r1b2rk1/1pq2pp1/p2p3p/2n1p3/3NPQ2/2NB4/PPP3PP/2KRR3 w - - 0 17')
        self.assertEqual(tal_native_bonus(b, move('d3c4')), 0.)
