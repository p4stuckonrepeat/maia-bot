import random
import unittest

import chess

from profiles.profile_first import choose, shortlist


def line(uci, cp, *replies):
    return tuple(chess.Move.from_uci(m) for m in (uci, *replies)), cp


def neutral(_board, _pv, _cp):
    return 0.0


class MaiaFirst(unittest.TestCase):
    def setUp(self):
        self.board = chess.Board()

    def select(self, weights, lines, reference, **kw):
        return choose(self.board, weights, lines, reference=reference,
                      bonus=kw.pop('bonus', neutral), cp_budget=kw.pop('cp_budget', 25), **kw)

    def test_shortlist_legal_bounded_and_tied_by_uci(self):
        priors = {'e2e4': -1, 'd2d4': -1, 'g1f3': -2, 'e2e5': 5,
                  'c2c4': float('nan')}
        self.assertEqual([m.uci() for m in shortlist(self.board, priors, size=2)],
                         ['d2d4', 'e2e4'])
        for bad in (0, 13, True, 1.5):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                shortlist(self.board, priors, size=bad)

    def test_maia_picks_non_reference_without_eval_rerank(self):
        found = self.select({'a2a3': -0.5, 'e2e4': -1.5},
                            [line('a2a3', 10), line('e2e4', 35)], line('e2e4', 35))
        self.assertEqual((found.move.uci(), found.source, found.delta_cp, found.safe_count),
                         ('a2a3', 'maia', 25, 2))

    def test_guard_does_not_make_out_of_budget_move(self):
        offered = []
        found = self.select({'a2a3': 0.0}, [line('a2a3', -250)], line('d2d4', 0),
                            bonus=lambda _b, pv, _cp: offered.append(pv) or 1000)
        self.assertEqual(offered, [])
        self.assertEqual((found.move.uci(), found.source, found.safe_count, found.delta_cp),
                         ('d2d4', 'engine_guard', 0, 0))

    def test_mate_is_not_a_centipawn_trade(self):
        self.board = chess.Board('7k/8/5KQ1/8/8/8/8/8 w - - 0 1')
        mate = chess.Move.from_uci('g6g7')
        child = self.board.copy()
        child.push(mate)
        self.assertTrue(child.is_checkmate())
        found = self.select({'g6h6': 0.0}, [line('g6h6', 500)], line('g6g7', 99999),
                            cp_budget=1000)
        self.assertEqual((found.move, found.source), (mate, 'engine_guard'))

    def test_do_not_enter_a_forced_mate_or_accelerate_it(self):
        priors = {'a2a3': -0.1, 'b2b3': -1.0, 'g1f3': -2.0}
        ref = line('e2e4', -100)
        found = self.select(priors, [line('a2a3', -99997), line('b2b3', -115)], ref,
                            cp_budget=1000)
        self.assertEqual((found.move.uci(), found.safe_count), ('b2b3', 1))
        found = self.select(priors, [line('a2a3', -99997), line('g1f3', -99995)],
                            line('g1f3', -99995), cp_budget=1000)
        self.assertEqual((found.move.uci(), found.safe_count), ('g1f3', 1))

    def test_seeded_choices_ignore_unsafe_moves_and_input_order(self):
        priors = {'e2e4': -1, 'd2d4': -1, 'a2a3': 0}
        inputs = [line('e2e4', 25), line('d2d4', 25), line('a2a3', -250)]
        ref = line('e2e4', 25)
        self.assertEqual(self.select(priors, inputs, ref).move.uci(), 'd2d4')
        def series(rows):
            rng = random.Random(31)
            return [self.select(priors, rows, ref, rng=rng).move.uci() for _ in range(32)]
        sample = series(inputs)
        self.assertEqual(sample, series(list(reversed(inputs))))
        self.assertEqual(set(sample), {'d2d4', 'e2e4'})

    def test_reject_bad_pv_and_isolate_bonus_from_input_board(self):
        priors = {'e2e4': 0}
        before = self.board.fen()
        partial = line('e2e4', 0)
        with self.assertRaises(ValueError):
            self.select(priors, [line('e2e4', 0, 'd2d4')], partial)
        def pushes(board, pv, _cp):
            board.push(pv[0])
            return 0
        self.select(priors, [partial], partial, bonus=pushes)
        self.assertEqual((self.board.fen(), self.board.move_stack), (before, []))
