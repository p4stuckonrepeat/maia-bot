"""Three-man conversion checks with no model or tablebase dependency."""
import unittest
from itertools import product

import chess

from .extension_play import adjust


class Conversion(unittest.TestCase):
    def check_choices(self, fen, choices, expected):
        root = chess.Board(fen + " - - 0 51")
        for board in (root, root.mirror()):
            moves = [root.parse_uci(u) for u in choices]
            if board.turn != root.turn:
                moves = [chess.Move(chess.square_mirror(m.from_square),
                                    chess.square_mirror(m.to_square), m.promotion) for m in moves]
            self.assertTrue(all(board.is_legal(m) for m in moves))
            for name, control in [('tal', 'rapid'), ('hikaru', 'bullet')]:
                for order, extension in product((list(range(len(moves))), list(reversed(range(len(moves))))), (False, True)):
                    with self.subTest(fen=board.fen(), player=name, order=order, extension=extension):
                        weights = adjust(name, board, [moves[i] for i in order],
                                         [list(choices.values())[i] for i in order],
                                         8 if name == 'hikaru' else None,
                                         control=control, extension=extension)
                        self.assertEqual({list(choices)[i] for i, w in zip(order, weights) if w},
                                         expected)
                        self.assertEqual(board.move_stack, [])

    def test_only_rook_wins(self):
        self.check_choices('8/k1P5/8/K7/8/8/8/8 w',
                           {'c7c8q': .9, 'c7c8r': .0001, 'a5b5': .0999}, {'c7c8r'})

    def test_unsupported_rook_is_not_created(self):
        self.check_choices('8/k1P5/8/K7/8/8/8/8 w',
                           {'c7c8q': .9, 'c7c8r': 0., 'a5b5': .1}, {'c7c8q', 'a5b5'})

    def test_both_major_promotions(self):
        self.check_choices('8/5k1P/8/5K2/8/8/8/8 w',
                           {'h7h8q': .2, 'h7h8r': .2, 'h7h8b': .2, 'f5g5': .4},
                           {'h7h8q', 'h7h8r'})

    def test_defender_can_take(self):
        self.check_choices('8/4k3/4R3/8/8/8/8/7K b',
                           {'e7e6': .0001, 'e7f8': .9999}, {'e7e6'})

    def test_stalemate_and_last_piece(self):
        self.check_choices('k7/8/2K5/8/8/4Q3/8/8 w',
                           {'e3b6': .999, 'e3e4': .001}, {'e3e4'})
        self.check_choices('8/4k3/8/8/8/8/8/3R3K w',
                           {'d1d7': .999, 'd1d4': .001}, {'d1d4'})

    def test_no_safe_supported_alternative(self):
        self.check_choices('8/4k3/8/8/8/8/8/3R3K w',
                           {'d1d7': .6, 'd1d6': .4, 'd1d4': 0.}, {'d1d6', 'd1d7'})

    def test_defender_can_delay_mate(self):
        for fen in ('8/k7/8/2K5/8/8/8/1Q6 b', '8/k7/2K5/8/8/8/8/1R6 b'):
            self.check_choices(fen, {'a7a6': .999, 'a7a8': .001}, {'a7a8'})

    def test_selected_mode_observed_clock(self):
        board = chess.Board('8/1P6/8/8/8/8/8/k1K5 w - - 0 51')
        moves = [board.parse_uci(m) for m in ('b7b8q', 'b7b8r')]
        for name in ('tal', 'hikaru'):
            for control in ('bullet', 'rapid'):
                for clock, extension in product((None, 0., 3., 3.01, 90.), (False, True)):
                    q, r = adjust(name, board, moves, [.4, .6], clock,
                                  control=control, extension=extension)
                    self.assertGreater(q, 0)
                    self.assertEqual(r == 0, control == 'bullet' and clock in (0., 3.))
                    b = chess.Board('8/k1P5/8/K7/8/8/8/8 w - - 0 51')
                    ms = [b.parse_uci(m) for m in ('c7c8q', 'c7c8r')]
                    q, r = adjust(name, b, ms, [.99, .01], clock, control=control, extension=extension)
                    self.assertEqual(q, 0)
                    self.assertGreater(r, 0)
