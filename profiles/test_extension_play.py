"""Regression positions for the extension presets. No browser required."""
from contextlib import ExitStack
import os
import unittest
from unittest.mock import patch

import chess
from fastapi import Response
import numpy as np

from . import extension_play as play
from . import extension_tactics as tactics
from .players import Players
from .practice_http import Request

BACK_RANK = '6k1/5ppp/8/8/8/7P/PPP2PP1/4R1K1 w - - 0 32'
CORNER = '7k/5Q2/6K1/8/8/8/8/8 w - - 0 42'


def line(sequence):
    board = chess.Board()
    for san in sequence.split():
        board.push_san(san)
    return board


def row(board, name, san):
    features, = play.features(name, board, [board.parse_san(san)])
    return dict(zip(play.FEATURES[name], features, strict=True))


class Gameplay(unittest.TestCase):
    def test_tal_threat_and_attacked_retreat(self):
        board = line('e4 e5 Nf3 Nc6')
        self.assertTrue(row(board, 'tal', 'Bb5')['new_threat'])
        self.assertFalse(row(board, 'tal', 'Be2')['new_threat'])
        self.assertTrue(row(board, 'tal', 'Ng1')['backward_quiet'])
        board.push_san('Bb5')
        board.push_san('a6')
        self.assertFalse(row(board, 'tal', 'Ba4')['backward_quiet'])

    def test_interrupted_preparation_and_lost_pawn(self):
        board = line('g3 a6 Nf3 a5 d3 h6')
        self.assertEqual(row(board, 'hikaru', 'Bg2')['opened_route'], .35)
        self.assertFalse(row(board.copy(stack=False), 'hikaru', 'Bg2')['opened_route'])
        board = line('d4 e5 dxe5 Nc6 Nf3 Nxe5')
        self.assertFalse(any(square == chess.E5 for _, square, _, _ in play.recent(board)))

    def test_prepared_square_and_pawn_race(self):
        board = line('g3 a6')
        self.assertEqual(row(board, 'hikaru', 'f4')['prepared_square'], 1.)
        board = chess.Board('8/5k1P/8/5K2/8/8/8/8 w - - 0 59')
        for b in (board, board.mirror()):
            moves = [m for m in b.legal_moves if m.promotion]
            weights = play.adjust('hikaru', b, moves, [1.] * len(moves), 2)
            by_piece = {m.promotion: w for m, w in zip(moves, weights)}
            self.assertGreater(by_piece[chess.QUEEN], by_piece[chess.ROOK])
            self.assertGreater(by_piece[chess.ROOK], by_piece[chess.BISHOP])

    def test_mates_stalemate_and_supported_moves(self):
        board = chess.Board(CORNER)
        moves = [board.parse_san(san) for san in ('Qg7#', 'Qh7#', 'Qe6', 'Qf8#')]
        a, b, draw, zero = play.finishes(board, moves, [2., 1., 1., 0.], 2.)
        self.assertEqual(a / b, 2.)
        self.assertGreater(b, 1.)
        self.assertLess(draw, .1)
        self.assertEqual(zero, 0.)

    def test_do_not_donate_the_last_rook(self):
        board = chess.Board('8/4k3/8/8/8/8/8/3R3K w - - 0 42')
        moves = [board.parse_san(san) for san in ('Rd7+', 'Rd4')]
        for name in ('hikaru', 'tal'):
            lost, safe = play.adjust(name, board, moves, [.5, .5], 5)
            self.assertLess(lost, safe / 5)

    def test_exposing_the_back_rank(self):
        board = chess.Board('r5k1/5ppp/8/8/3Q4/8/5PPP/6K1 w - - 0 31')
        moves = [board.parse_san(san) for san in ('Qh4', 'h3')]
        self.assertLess(play.finishes(board, moves, [.5, .5], 3)[0], .1)
        # No verified alternative in the plausible choices.
        self.assertEqual(play.finishes(board, moves, [.999, .001], 3), [.999, .001])

    def test_tal_queen_abandoned_and_knight_fork(self):
        for fen, bad, good in (
            ('4k3/p7/8/8/4n3/8/PP3Q2/4K3 w - - 0 42', 'a3', 'Qf3'),
            ('6k1/p7/8/6n1/3Q4/8/P7/4K3 w - - 0 32', 'a3', 'Qd5+'),
            ('4R3/6pk/NP6/Pr3p2/6p1/8/5KPP/8 w - - 1 46', 'Nc5', 'Nc7'),
        ):
            board = chess.Board(fen)
            moves = [board.parse_san(m) for m in (bad, good)]
            for b, ms in ((board, moves), (board.mirror(), [
                    chess.Move(chess.square_mirror(m.from_square), chess.square_mirror(m.to_square))
                    for m in moves])):
                self.assertTrue(all(b.is_legal(m) for m in ms))
                danger, safer = tactics.tal_weights(b, ms, [.55, .45])
                self.assertLess(danger, safer / 2)
                self.assertEqual(tactics.tal_weights(b, ms, [.98, .02]), [.98, .02])

    def test_tal_keeps_recaptures_and_attacking_sacrifices(self):
        for fen, san in (
            ('r1b2rk1/4bppp/1q2pn2/3p4/1P6/P2B4/1B1NQPPP/R3R1K1 b - - 0 16', 'Ba6'),
            ('1r4k1/2qpn1pp/p1p1pr2/2b5/2P2P2/3B4/PP4PP/R1BQ1R1K w - - 2 20', 'Bxh7+'),
            ('3r4/pp3pkp/6p1/8/4P1P1/4Qb2/PqP2P1P/2R1K1R1 b - - 3 22', 'Qxc2'),
        ):
            board = chess.Board(fen)
            move = board.parse_san(san)
            earned = tactics.gain(board, move)
            board.push(move)
            self.assertLess(tactics.exposure(board, earned, attacking=True), 2)
            if san == 'Qxc2':
                self.assertGreaterEqual(tactics.exposure(board, earned), 8)
                board.push_san('Rxc2')
                self.assertTrue(play.allows_mate(board))

    def test_exchange_special_moves_and_pins(self):
        board = line('e4 a6 e5 d5')
        self.assertEqual(tactics.gain(board, board.parse_san('exd6')), 1)
        board = chess.Board('7k/8/8/8/8/8/p7/3R2K1 b - - 0 44')
        self.assertIn(board.parse_san('a1=Q'), list(tactics.captures(board)))
        self.assertEqual(tactics.exposure(board, 0), 0)  # Rxa1
        board.remove_piece_at(chess.D1)
        self.assertEqual(tactics.exposure(board, 0), 8)
        board = chess.Board('4k3/4n3/8/5Q2/8/8/8/K3R3 b - - 0 30')
        self.assertTrue(board.is_pinned(chess.BLACK, chess.E7))
        self.assertEqual(tactics.exposure(board, 0), 0)

    def test_hikaru_shares_only_the_credible_pool(self):
        board = chess.Board('4k3/p7/8/8/4n3/8/PP3Q2/4K3 w - - 0 42')
        moves = [board.parse_san(s) for s in ('Qf3', 'Qg2', 'a3', 'b3', 'a4')]
        weights = [.64, .22, .13, .01, 0.]
        result = tactics.hikaru_weights(board, moves, weights, 40)
        self.assertLess(result[0], weights[0])
        self.assertGreater(result[1], weights[1])
        self.assertEqual(result[2:], weights[2:])
        self.assertAlmostEqual(sum(result), 1.)
        self.assertEqual(tactics.hikaru_weights(board, moves, [.96, .04, 0, 0, 0], 40),
                         [.96, .04, 0, 0, 0])
        recapture = line('e4 c5 Nf3 d6 d4 cxd4')
        ms = [recapture.parse_san(s) for s in ('Nxd4', 'Qxd4')]
        self.assertEqual(tactics.hikaru_weights(recapture, ms, [.7, .3], 40), [.7, .3])

    def test_hikaru_clock_interpolation_preserves_real_zero(self):
        self.assertEqual(play.bullet_clocks(0, None, None), (60., 60.))
        self.assertEqual(play.bullet_clocks(125, None, None), (9.6, 5.1))
        self.assertEqual(play.bullet_clocks(125, 0., None), (0., 5.1))
        self.assertEqual(play.bullet_clocks(125, None, 0.), (9.6, 0.))
        self.assertEqual(play.bullet_clocks(210, None, None), (5., 2.3))
        self.assertEqual(play.bullet_clocks(210, 14., 16.), (14., 16.))
        self.assertAlmostEqual(play.bullet_clocks(120, None, None)[0], 11.175)

    @patch.dict(os.environ, {'TOBY_DIR': 'fixture'})
    def test_clock_estimates_only_for_extension_one_minute_bullet(self):
        with patch('profiles.toby.Toby') as worker, ExitStack() as stack:
            players = Players(stack)
            board = chess.Board(BACK_RANK)
            predict = worker.return_value.predict
            n = board.legal_moves.count()
            predict.return_value = [1/n]*n
            for profile, options in [('hiraku', {}), ('tal', dict(extension=True)),
                                     ('hiraku', dict(extension=True, base=120)),
                                     ('hiraku', dict(extension=True, increment=1)),
                                     ('hiraku', dict(extension=True, control='rapid'))]:
                players._distribution(profile, board, **options)
                self.assertEqual(predict.call_args.args[3:], (None, None))
            players._distribution('hiraku', board, extension=True)
            self.assertEqual(predict.call_args.args[3:], play.bullet_clocks(board.ply(), None, None))

    def test_order_and_history_unchanged(self):
        board = line('e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Be3 e5 Nb3 Be6 f3 Nbd7 Qd2 b5 g4 h6')
        before = board.fen(), list(board.move_stack)
        moves = list(board.legal_moves)
        weights = list(range(len(moves)))
        for player in ('tal', 'hikaru'):
            scores = play.adjust(player, board, moves, weights, 3.)
            reverse = play.adjust(player, board, moves[::-1], weights[::-1], 3.)
            np.testing.assert_allclose(scores, reverse[::-1])
            self.assertEqual(scores[0], 0.)
            self.assertEqual((board.fen(), board.move_stack), before)

    @patch.dict(os.environ, {'TOBY_DIR': 'fixture'})
    def test_routing_and_single_prediction(self):
        with patch('profiles.toby.Toby') as worker, ExitStack() as stack:
            players = Players(stack)
            board = chess.Board(BACK_RANK)
            n = board.legal_moves.count()
            predict = worker.return_value.predict
            predict.return_value = [1/n]*n
            with patch.object(play, 'adjust', wraps=play.adjust) as adjust:
                players.pick('tal', board)
                players.pick('hiraku', board, practice=True)
                players.pick('hiraku', chess.Board(), extension=True)
                adjust.assert_not_called()
                predict.reset_mock()
                for profile, target, control in [('tal', 2720, 'rapid'), ('hiraku', 3200, 'bullet')]:
                    req = Request(fen=BACK_RANK, personality=profile, target_elo=target)
                    reply = players.reply(req, board, Response(), 'test', control)
                    self.assertEqual(reply['gameplay'], play.VERSION)
                    self.assertTrue(board.is_legal(chess.Move.from_uci(reply['uci'])))
                self.assertEqual(adjust.call_count, 2)
                self.assertEqual(predict.call_count, 2)

    @unittest.skipUnless(os.getenv('TOBY_DIR'), 'Needs installed Toby')
    def test_network_mate_probabilities(self):
        with ExitStack() as stack:
            players = Players(stack)
            for tag, name, clock in [('tal', 'tal', None), ('hiraku', 'hikaru', 3.)]:
                for fen in (BACK_RANK, CORNER, '7k/8/6K1/8/8/8/8/R7 w - - 0 42'):
                    board = chess.Board(fen)
                    moves, old, _ = players._distribution(tag, board, clock=clock,
                        opponent_clock=5 if clock else None)
                    new = play.adjust(name, board, moves, old, clock)
                    mates = [i for i, move in enumerate(moves) if board.san(move).endswith('#')]
                    before, after = [sum(w[i] for i in mates)/sum(w) for w in (old, new)]
                    print('extension mate probability', name, fen, round(before, 4), round(after, 4))
                    self.assertGreater(after, before)
                    self.assertLess(after, 1.)
