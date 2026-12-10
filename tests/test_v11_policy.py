import math
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import chess

from research.v6_independent.test_long_horizon import Fake
from tal.v10_policy import BudgetReached
from tal.v11_policy import Tal11, TalSearch11, PROFILES, leaf_value, own_candidates
from tests.test_v10_policy import Neutral


class Search(TalSearch11):
    def __init__(self, mode="rapid", **kwargs):
        super().__init__(None, Neutral(), mode, **kwargs)
        self.depths = []
    def predict(self, boards):
        return Fake.predict(self, boards)


class PolicyTests(unittest.TestCase):
    def test_post_book_choices_are_not_sampled_from_candidates(self):
        class NoBook:
            def pick(self, *_):
                return None
        policy = Tal11(None, Neutral(), NoBook())
        policy.policies = {mode: Search(mode) for mode in PROFILES}
        b = chess.Board()
        for u in ('e2e4', 'c7c5', 'g1f3', 'd7d6'):
            b.push_uci(u)
        for mode in PROFILES:
            a = policy.select(b, mode, 'game_seed_one_1234')
            first = policy.last_policy
            z = policy.select(b, mode, 'game_seed_two_5678')
            self.assertEqual(a, z)
            self.assertEqual(first, policy.last_policy)
            self.assertFalse(policy.last_stats['cache_hit'])

    def test_blitz_checks_time_between_small_batches(self):
        s = Search('blitz')
        s.last_boards, s.deadline = 0, .25
        now, sizes = [0.], []
        def predict(boards):
            sizes.append(len(boards))
            now[0] += .1*len(boards)
            return [None]*len(boards)
        s.predict = predict
        with patch('tal.v11_policy.time.monotonic', side_effect=lambda: now[0]):
            with self.assertRaisesRegex(BudgetReached, 'time'):
                s.batch([chess.Board() for _ in range(9)])
        self.assertEqual(sizes, [2, 2])
        self.assertEqual(s.last_boards, 4)
        self.assertEqual(s.continuation_evidence, [])

    def test_all_modes_are_legal_bounded_and_keep_history(self):
        b = chess.Board()
        for u in ("e2e4", "c7c5", "g1f3", "d7d6"):
            b.push_uci(u)
        original = b.fen(), list(b.move_stack)
        for mode, profile in PROFILES.items():
            s = Search(mode)
            with patch("tal.v10_policy.triggers", return_value=["forcing"]):
                p = s.weights(b)
            self.assertEqual(set(p), {m.uci() for m in b.legal_moves})
            self.assertAlmostEqual(sum(p.values()), 1)
            self.assertLessEqual(s.last_boards, profile.max_boards)
            self.assertLessEqual(s.last_depth, profile.max_depth)
            self.assertEqual(original, (b.fen(), b.move_stack))
            for horizon in s.last_stats['continuation_evidence']:
                self.assertTrue(all(1 <= line['own_alternatives'] <= 2 for line in horizon))

    def test_mode_is_given_to_every_native_prediction(self):
        board = chess.Board()
        captured = []
        def batch(items):
            captured.extend(items)
            return [SimpleNamespace(moves={m.uci(): 1/board.legal_moves.count() for m in board.legal_moves},
                                    inputs=SimpleNamespace(time_control=i.time_control)) for i in items]
        module = SimpleNamespace(PositionInput=lambda b, **kw: SimpleNamespace(board=b, **kw))
        for mode in PROFILES:
            s = TalSearch11(SimpleNamespace(net=SimpleNamespace(predict_batch=batch)), Neutral(), mode)
            with patch.dict(sys.modules, {'chessds_dsc.predictor': module}):
                result = s.predict([board, board.copy(stack=True)])
            self.assertEqual(len(result), 2)
            self.assertTrue(all(i.time_control == mode for i in captured[-2:]))
            self.assertTrue(all(i.board.fen() == board.fen() for i in captured[-2:]))

    def test_optional_claim_has_value_for_its_owner_and_is_not_compulsory(self):
        b = chess.Board("7k/8/8/8/8/8/6RK/8 w - - 100 52")
        losing = SimpleNamespace(wdl=SimpleNamespace(win=.1, draw=.1, loss=.8))
        winning = SimpleNamespace(wdl=SimpleNamespace(win=.8, draw=.1, loss=.1))
        self.assertAlmostEqual(leaf_value(b, b.turn, losing), .5)
        self.assertAlmostEqual(leaf_value(b, not b.turn, losing), .5)
        self.assertAlmostEqual(leaf_value(b, b.turn, winning), .85)
        self.assertAlmostEqual(leaf_value(b, not b.turn, winning), .15)

    def test_own_continuation_can_reject_a_plausible_but_refuted_move(self):
        b = chess.Board()
        p = {m.uci(): 0. for m in b.legal_moves}
        p.update(e2e4=.55, d2d4=.45)
        pred = SimpleNamespace(moves=p)
        s = Search('rapid')
        s.last_boards = 0
        s.deadline = math.inf
        def batch(boards):
            out = []
            for board in boards:
                moves = {m.uci(): 1/board.legal_moves.count() for m in board.legal_moves}
                good = board.move_stack[0].uci() == 'd2d4'
                value = .9 if good else .1
                out.append(SimpleNamespace(moves=moves,
                    wdl=SimpleNamespace(win=value, draw=0., loss=1-value)))
            return out
        s.batch = batch
        with patch('tal.v11_policy.reply_pool', side_effect=lambda board, p, k: sorted(p)[:2]):
            lines, _ = s.advance([('root', 1., b)], [pred], b.turn)
        self.assertEqual(lines[0][2].move_stack[0].uci(), 'd2d4')
        self.assertEqual(s.continuation_evidence[0][0]['own_alternatives'], 2)
        self.assertEqual(s.continuation_evidence[0][0]['own_move'], 'd2d4')
        self.assertEqual(b.fen(), chess.STARTING_FEN)

    def test_incomplete_horizon_does_not_publish_partial_evidence(self):
        b = chess.Board()
        p = {m.uci(): 1/b.legal_moves.count() for m in b.legal_moves}
        s = Search()
        calls = 0
        def batch(boards):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise BudgetReached('time')
            return Fake.predict(s, boards)
        s.batch = batch
        with self.assertRaises(BudgetReached):
            s.advance([('root', 1., b)], [SimpleNamespace(moves=p)], b.turn)
        self.assertEqual(s.continuation_evidence, [])

    def test_immediate_decisions_and_cache_need_no_model(self):
        class NoBook:
            def pick(self, *_):
                raise AssertionError('book should not be reached')
        p = Tal11(None, Neutral(), NoBook())
        b = chess.Board('8/8/8/8/8/1k6/r7/K7 w - - 0 1')
        self.assertEqual(p.select(b, 'bullet'), 'a1b1')
        self.assertEqual(p.select(b, 'bullet'), 'a1b1')
        self.assertTrue(p.last_stats['cache_hit'])
        self.assertEqual(p.last_stats['evaluated_boards'], 0)


if __name__ == '__main__':
    unittest.main()
