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
from . import tal_rapid
from . import extension_plans as plans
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
    def test_chrome_sacrifice_preference_requires_a_continuation(self):
        board = chess.Board('8/6k1/4ppPr/p3q3/3p1Q2/P1p3R1/2P2P2/6K1 w - - 0 34')
        moves = [board.parse_san(m) for m in ('Qxh6+', 'Qc1')]
        prior = [.3, .7]
        snapshot = board.fen(), list(board.move_stack)
        def share(name, chrome, clock):
            scores = play.adjust(name, board, moves, prior, clock, control='bullet', extension=chrome)
            self.assertTrue(all(w > 0 for w in scores))
            return scores[0] / sum(scores)
        tal = share('tal', True, 30)
        self.assertGreater(tal, share('tal', False, 30) + .1)
        self.assertGreater(tal, share('hikaru', True, 30))
        self.assertGreater(tal, share('tal', True, 2))
        self.assertEqual((board.fen(), board.move_stack), snapshot)
        # Without the pawn that will promote, the same queen check loses its case.
        board.set_piece_at(chess.G6, chess.Piece(chess.PAWN, chess.BLACK))
        self.assertAlmostEqual(share('tal', True, 30), share('tal', False, 30))
        self.assertEqual(play.adjust('tal', board, moves, [0., 1.], 30,
                                     control='bullet', extension=True)[0], 0.)

    def test_chrome_motifs_are_color_symmetric(self):
        from .extension_intent import motif
        for name, fen, san, label in [
            ('tal', 'r2r2k1/pbq1ppbp/1pn3p1/3P4/4P3/3B1N2/P3QPPP/1RBR2K1 b - - 0 15',
             'Nd4', 'challenge king defender'),
            ('tal', 'r4rk1/1bqnppbp/p2p1np1/1p3P2/4P2Q/2NB1N2/PPP3PP/R1B2RK1 w - - 1 13',
             'fxg6', 'shelter break'),
            ('tal', '3r1r1k/1p1nqppp/p3b3/4P3/4N3/P2B2Q1/1PP2RPP/R6K w - - 5 23',
             'Ng5', 'opened attacking line'),
            ('hikaru', 'rn3rk1/ppp2pbp/3p1qp1/8/2P1P3/2N5/PP2QPPP/R1B2RK1 w - - 0 11',
             'Nd5', 'supported major-piece threat'),
            ('hikaru', 'rn2k2r/pp3pp1/1q2pnp1/3p4/1bPN1B2/1PN1P3/P4PPP/R2Q1RK1 w kq - 1 12',
             'Na4', 'defense with tempo'),
            ('hikaru', '8/5pk1/P5p1/8/2Q5/2P3P1/5P2/3rqBK1 b - - 0 53',
             'Rd2', 'seventh-rank invasion'),
            ('hikaru', '8/3n4/4k2p/1Pp4p/p1N5/P5P1/5P2/4K3 w - - 5 47',
             'b6', 'supported passer'),
        ]:
            board = chess.Board(fen)
            move = board.parse_san(san)
            mirror = chess.Move(chess.square_mirror(move.from_square), chess.square_mirror(move.to_square))
            for b, m in ((board, move), (board.mirror(), mirror)):
                self.assertTrue(b.is_legal(m))
                after = b.copy()
                after.push(m)
                self.assertEqual(motif(name, b, after, m), label, san)

    def test_chrome_hikaru_prefers_supported_tempo(self):
        board = chess.Board('rn3rk1/ppp2pbp/3p1qp1/8/2P1P3/2N5/PP2QPPP/R1B2RK1 w - - 0 11')
        moves = [board.parse_san(m) for m in ('Nd5', 'Be3')]
        def prob(name, chrome, reverse=False):
            ms, prior = (moves[::-1], [.7, .3]) if reverse else (moves, [.3, .7])
            scores = play.adjust(name, board, ms, prior, 30, control='bullet', extension=chrome)
            return scores[int(reverse)] / sum(scores)
        gain = prob('hikaru', True) - prob('hikaru', False)
        self.assertGreater(gain, .1)
        self.assertGreater(gain, prob('tal', True) - prob('tal', False))
        self.assertAlmostEqual(prob('hikaru', True), prob('hikaru', True, True))

    def test_unrelated_check_is_not_follow_through(self):
        from .extension_intent import live_memory, continuation
        b = chess.Board('4k3/pp6/8/6N1/8/8/1P5P/4KR2 w - - 0 1')
        for u in ('g5e6', 'a7a6'):
            b.push_uci(u)
        memory = live_memory(b, 3)
        unrelated, coordinated = (b.parse_uci(u) for u in ('e6c7', 'f1f8'))
        self.assertTrue(b.gives_check(unrelated) and b.gives_check(coordinated))
        self.assertEqual(continuation(b, unrelated, 'forcing check', memory), 0.)
        self.assertEqual(continuation(b, coordinated, 'forcing check', memory), 1.)
        b = chess.Board('4k3/pp6/8/8/6R1/8/1P5P/4K3 w - - 0 1')
        for u in ('g4f4', 'a7a6'):
            b.push_uci(u)
        self.assertEqual(continuation(b, b.parse_uci('f4f8'), 'forcing check', live_memory(b, 3)), 1.)

    def test_supported_immediate_mate_for_both_profiles(self):
        b = chess.Board('7k/8/5KQ1/8/8/8/8/8 w - - 0 1')
        moves = [b.parse_uci(s) for s in ('g6g7', 'g6g5')]
        state = b.fen(), list(b.move_stack)
        for name, control in (('tal', 'rapid'), ('hikaru', 'bullet')):
            for clock in (None, 5., 35.):
                for extension in (False, True):
                    scores = play.adjust(name, b, moves, [.01, .99], clock, control=control, extension=extension)
                    self.assertEqual(scores[0] / sum(scores), 1.)
                    self.assertEqual(scores[1], 0.)
                unsupported, _ = play.finishes(b, moves, [0., 1.], clock)
                self.assertEqual(unsupported, [0., 1.])
        self.assertEqual((b.fen(), b.move_stack), state)

    def test_generic_motif_cannot_reward_clean_material_loss(self):
        from .extension_intent import express, consider
        cases = [
            ('tal','6rk/7p/6q1/1p1pN3/3P1b2/2P5/1P5P/4RQ1K b - - 3 31', ('Qc2','Qf6'), .18, None, set(), False),
            ('tal','8/6k1/4ppPr/p3q3/3p1Q2/P1p3R1/2P2P2/6K1 w - - 0 34', ('Qxh6+','Qc1'), .30, 30, {0}, True),
            ('tal','1r1nkn1r/4bp1p/p1p4B/1pqpPQ2/8/1B5P/PP1N2P1/R4R1K w k - 1 23', ('Ne4','Qf6'), .30, None, {0}, True),
            ('hikaru','rn3rk1/ppp2pbp/3p1qp1/8/2P1P3/2N5/PP2QPPP/R1B2RK1 w - - 0 11', ('Nd5','Be3'), .30, 30, set(), True),
        ]
        for name, fen, sans, p, clock, offers, uplift in cases:
            with self.subTest(san=sans[0]):
                b = chess.Board(fen)
                ms = [b.parse_san(s) for s in sans]
                w = [p, 1-p]
                args = (name,b,ms,w,w,{0,1}-offers,clock,clock is not None,[],offers)
                before = consider(*args[:-1])
                after = express(*args)
                if uplift:
                    self.assertGreater(after[0], before[0])
                else:
                    self.assertEqual(after, before)
                self.assertAlmostEqual(sum(after),sum(w))
                self.assertEqual(b.fen(),fen)

    def test_chrome_remembers_a_live_target_only(self):
        from .extension_intent import live_memory, continuation
        b = line('e4 e5 Nf3 Nc6 Bc4 Bc5 O-O d6 d3 Nf6 Bg5 O-O')
        move = b.parse_san('Bxf6')
        self.assertEqual(continuation(b, move, 'capture', live_memory(b, 3)), 1.)
        self.assertFalse(live_memory(b.copy(stack=False), 3))
        b.push_san('Nc3')
        b.push_san('a6')
        self.assertEqual(continuation(b, move, 'capture', live_memory(b, 3)), .65)
        self.assertEqual(continuation(b, move, 'capture', live_memory(b, 1)), 0.)
        b.pop()
        b.push_san('Nd7')
        self.assertFalse(any(t & chess.BB_F6 for _, _, t, _, _ in live_memory(b, 3)))
        b.pop()
        b.push_san('Bxf2+')
        b.push_san('Rxf2')
        b.push_san('h6')
        self.assertEqual(continuation(b, move, 'capture', live_memory(b, 3)), .4)
        b.push_san('Bh4')
        b.push_san('a6')
        self.assertFalse(any(s == chess.G5 for _, s, *_ in live_memory(b, 3)))

    def test_chrome_continuation_does_not_require_a_new_threat(self):
        from .extension_intent import consider
        b = line('e4 e5 Nf3 Nc6 Bc4 Bc5 O-O d6 d3 Nf6 Bg5 O-O')
        moves = [b.parse_san(m) for m in ('Nc3','Bxf6','a3','h3')]
        prior = [.48,.08,.44,0.]
        snapshot = b.fen(), list(b.move_stack)
        def choose(board, clock, profile, pool={0,1,2,3}):
            return consider(profile, board, moves, prior, prior, pool, clock,
                            True, play.recent(board))
        for name in ('tal','hikaru'):
            calm = choose(b, 45, name)
            rush = choose(b, 2, name)
            self.assertGreater(calm[1], prior[1])
            self.assertGreater(rush[1], calm[1])
            self.assertAlmostEqual(sum(rush), 1.)
            self.assertEqual(rush[2:], prior[2:])
            self.assertEqual(choose(b.copy(stack=False), 2, name), prior)
            self.assertEqual(choose(b, 2, name, {0,2,3}), prior)
        self.assertEqual(snapshot, (b.fen(), b.move_stack))

    def test_chrome_bullet_rush_prioritizes_direct_threats(self):
        from .extension_intent import consider
        b = line('e4 e5 Nf3 Nc6 Bc4 Bc5 O-O d6 d3 Nf6 Bg5 O-O')
        moves = [b.parse_san(m) for m in ('Nc3','d4','a3')]
        prior = [.85,.07,.08]
        for name in ('tal','hikaru'):
            scores = [consider(name, b, moves, prior, prior, {0,1,2}, clock,
                               True, play.recent(b)) for clock in (50, 15, 2)]
            self.assertTrue(.07 < scores[0][1] < scores[1][1] < scores[2][1])
            self.assertEqual([x[2] for x in scores], [.08] * 3)
            self.assertEqual(consider(name, b, moves, prior, prior, {0,1,2},
                                      2, False, play.recent(b)), scores[0])

    def test_chrome_keeps_mates_and_recaptures(self):
        for board, options in [
            (chess.Board(BACK_RANK), ('Re8#', 'a4')),
            (line('e4 e5 Nf3 Nc6 Bc4 Bc5 O-O d6 d3 Nf6 Bg5 h6 Bxf6'), ('Qxf6','gxf6')),
            (chess.Board('3r1qk1/p1r1R2p/Bp4p1/3b4/3b4/P1B4P/5PP1/3QR1K1 b - - 1 27'),
             ('Rxe7','Qxf2+'))]:
            moves = [board.parse_san(m) for m in options]
            for name in ('tal','hikaru'):
                args = name, board, moves, [.74,.26], 3
                for mode in ('bullet','rapid'):
                    self.assertEqual(play.adjust(*args, control=mode),
                                     play.adjust(*args, control=mode, extension=True))

    @patch.dict(os.environ, {'TOBY_DIR': 'fixture'})
    def test_chrome_only_and_bullet_clock(self):
        from .extension_intent import VERSION
        with patch('profiles.toby.Toby') as worker, ExitStack() as stack:
            players = Players(stack)
            b = line('e4 f6')
            n = b.legal_moves.count()
            predict = worker.return_value.predict
            predict.return_value = [1/n]*n
            for profile, target in [('tal',2720),('hiraku',3200)]:
                req = Request(fen=b.fen(), personality=profile, target_elo=target,
                              side='w', time_control='bullet', instant_book=True,
                              observed_positions=[], clock_ms=0, opponent_clock_ms=4200)
                with patch.object(play, 'adjust', wraps=play.adjust) as adjust:
                    legacy = players.reply(req,b,Response(),'test','bullet')
                    self.assertNotEqual(legacy['gameplay'], VERSION)
                    self.assertFalse(adjust.call_args.kwargs['extension'])
                    req.extension_policy = VERSION
                    chrome = players.reply(req,b,Response(),'test','bullet')
                    self.assertEqual(chrome['gameplay'], VERSION)
                    self.assertTrue(adjust.call_args.kwargs['extension'])
                    self.assertEqual(adjust.call_args.args[4], 0.)
                    self.assertEqual(predict.call_args.args[3:], (0.,4.2))
                    req.observed_positions = None
                    players.reply(req,b,Response(),'test','bullet')
                    self.assertFalse(adjust.call_args.kwargs['extension'])
                    players.pick(profile,b,control='bullet')
                    self.assertFalse(adjust.call_args.kwargs['extension'])
                    self.assertEqual(adjust.call_count,4)

    def test_marginal_preparation_needs_more_than_incidental_support(self):
        board = line('g3 a6')
        moves = [board.parse_san(m) for m in ('f4', 'Bg2')]
        reasons = plans.ideas(board, moves, [0, 1], play.recent(board), marginal={0, 1})
        self.assertEqual(reasons, {0: '', 1: 'prepared'})
        contested = line('d4 Nf6 g3 Nh5')
        self.assertEqual(plans.ideas(contested, moves, [0], play.recent(contested),
                                     marginal={0})[0], 'prepared')

    def test_small_quiet_plan_cannot_stack_scramble_and_style_bonuses(self):
        board = line('e4 c5 Nc3 e6 Nf3 a6 d4 cxd4 Nxd4 Qc7 Bd3 Be7 Qe2 d6 '
                     'f4 Nd7 Bd2 Ngf6 O-O h5 Kh1 Ng4 Rae1 Bf6 Nb3 b5 h3 Nh6 '
                     'e5 dxe5 Ne4 Be7 Ng5')
        moves = [board.parse_san(m) for m in ('Bxg5', 'Nf6', 'Bb7')]
        prior = [.7, .04, .26]
        for name in ('tal', 'hikaru'):
            scores = play.alternatives(name, board, moves, prior, 3,
                                       play.features(name, board, moves), {0, 1, 2}, bullet=True)
            self.assertGreater(scores[1], 0.)
            self.assertLessEqual(scores[1], 1.65 * prior[1] + 1e-10)
            self.assertAlmostEqual(sum(scores), sum(prior))

    def test_known_mate_threat_also_applies_beyond_top_ten(self):
        board = chess.Board('8/1R4p1/2kNp3/7p/8/4bnPP/PP3r2/7K w - - 3 43')
        moves = [board.parse_san(m) for m in ('Rb6+', 'Rc7+', 'Rb8', 'Rxg7', 'Rf7',
                                             'Re7', 'Rd7', 'Ra7', 'Rb5', 'Rb4', 'g4')]
        prior = [1.] * 10 + [.2]
        before = board.fen()
        scores, safe = play.finishes(board, moves, prior, 3)
        self.assertEqual(scores[0], 1.)
        self.assertIn(0, safe)
        self.assertAlmostEqual(scores[-1], .2 * .06)
        self.assertEqual(board.fen(), before)
        self.assertEqual(play.finishes(board, moves[::-1], prior[::-1], 3)[0][::-1], scores)

    def test_real_sacrifices_need_a_continuation_after_acceptance(self):
        # Tal vs Kortschnoj, Hikaru vs Arash_Tahbaz, Tal vs Teschner, Little_Skib vs Hikaru.
        cases = [
            ('8/6k1/4ppPr/p3q3/3p1Q2/P1p3R1/2P2P2/6K1 w - - 0 34',
             'Qxh6+', 'Kxh6', 'g7', chess.G6),
            ('r2r2k1/1pq2pb1/p4np1/2p1nb2/2P1p2p/1PN1P2P/PBQ1BPP1/R3RNK1 b - - 5 19',
             'Nf3+', 'gxf3', 'exf3', chess.E2),
            ('1r1nkn1r/4bp1p/p1p4B/1pqpPQ2/8/1B5P/PP1N2P1/R4R1K w k - 1 23',
             'Ne4', 'dxe4', 'Rac1', chess.C5),
            ('8/4bpk1/1p1n2p1/2pPp3/2P1P3/3B1P1P/r2B2P1/2RK4 b - - 7 40',
             'Rxd2+', 'Kxd2', 'Bg5+', chess.C1),
        ]
        for fen, san, take, idea, key in cases:
            board = chess.Board(fen)
            move = board.parse_san(san)
            earned = tactics.gain(board, move)
            board.push(move)
            for position, square in [(board, move.to_square),
                                     (board.mirror(), chess.square_mirror(move.to_square))]:
                state = position.fen(), list(position.move_stack)
                self.assertTrue(tactics.practical_offer(position, square, earned))
                self.assertEqual((position.fen(), position.move_stack), state)
            control = board.copy()
            if key == chess.G6:
                control.set_piece_at(key, chess.Piece(chess.PAWN, chess.BLACK))
            else:
                control.remove_piece_at(key)
            self.assertTrue(control.is_valid())
            self.assertFalse(tactics.practical_offer(control, move.to_square, earned))
            board.push_san(take)
            board.push_san(idea)

    def test_actual_acceptance_keeps_the_queen_chase_alive(self):
        board = chess.Board('1r1nkn1r/4bp1p/p1p4B/1pqpPQ2/8/1B5P/PP1N2P1/R4R1K w k - 1 23')
        board.push_san('Ne4')
        board.push_san('dxe4')
        moves = [board.parse_san(m) for m in ('Rac1', 'Rad1', 'Rfc1')]
        prior = [.32, .68, 0.]
        snapshot = board.fen(), list(board.move_stack)
        scores = tactics.continue_offer(board, moves, prior, {0, 1, 2})
        self.assertGreater(scores[0], .4)
        self.assertEqual(scores[2], 0.)
        self.assertAlmostEqual(sum(scores), 1.)
        self.assertEqual(tactics.continue_offer(board, moves, prior, {1}), prior)
        self.assertEqual(tactics.continue_offer(board.copy(stack=False), moves, prior, {0, 1}), prior)
        self.assertEqual((board.fen(), board.move_stack), snapshot)

    def test_queen_check_against_a_defended_rook_is_not_compensation(self):
        board = chess.Board('5Q2/p7/1p2p1p1/7k/3PPR2/2r5/P3q1PK/8 b - - 20 47')
        board.push_san('Rh3+')
        self.assertFalse(tactics.practical_offer(board, chess.H3, 0))

    def test_supported_offer_keeps_risk_label_and_never_appears_from_zero(self):
        board = chess.Board('8/6k1/4ppPr/p3q3/3p1Q2/P1p3R1/2P2P2/6K1 w - - 0 34')
        moves = [board.parse_san(s) for s in ('Qxh6+', 'Qc1')]
        for name in ('tal', 'hikaru'):
            scores, risky = tactics.exchange_weights(board, moves, [.3, .7], player=name)
            self.assertIn(0, risky)
            self.assertGreater(scores[0], .24)
            self.assertLess(scores[0], .3)
            self.assertEqual(tactics.exchange_weights(board, moves, [0., 1.], player=name)[0][0], 0.)

    def test_tal_quiet_plans_keep_weight_without_reviving_the_tail(self):
        board = line('e4 e5 Nf3 Nc6 Bc4 Bc5 O-O d6 d3 Nf6 Bg5 O-O')
        moves = [board.parse_san(m) for m in ('Nc3', 'Re1', 'a3', 'h3', 'a4')]
        prior = [.68, .16, .12, .04, 0.]
        result = play.adjust('tal', board, moves, prior, None, control='rapid')
        self.assertGreater(result[0], result[1])
        self.assertGreater(result[1], .20)
        self.assertLess(result[3], .01)
        self.assertEqual(result[4], 0.)
        self.assertAlmostEqual(sum(result), 1.)

    def test_hikaru_secondary_preparation_scales_with_pressure(self):
        board = line('e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Be3 e5 Nb3 Be6 f3 Nbd7 Qd2 b5 g4 h6')
        moves = [board.parse_san(m) for m in ('Nd5', 'Bg2')]
        rows = play.features('hikaru', board, moves)
        calm, rushed = [play.alternatives('hikaru', board, moves, [.85, .15],
                        clock, rows, {0, 1}, bullet=True) for clock in (40, 2)]
        self.assertTrue(.15 < calm[1] < .21)
        self.assertGreater(rushed[1], calm[1] + .05)
        for scores in (calm, rushed):
            self.assertAlmostEqual(sum(scores), 1.)
            self.assertGreater(scores[0], scores[1])

    def test_personal_plans_take_from_favorite_only(self):
        reasons = {0: 'development', 1: 'king attack', 2: 'prepared', 3: 'check', 4: 'reversal', 5: 'fork'}
        start = [.6, .13, .13, .07, .06, .01]
        for name in ('tal', 'hikaru'):
            scores = start.copy()
            play.back_plans(name, scores, start, 0, reasons, 1., False)
            self.assertEqual(start[3:], scores[3:])
            self.assertLess(scores[0], start[0])
            self.assertGreater(min(scores[1:3]), start[1])
            self.assertEqual(scores[1] > scores[2], name == 'tal')
            self.assertAlmostEqual(sum(scores), sum(start))


    def test_tal_finds_mate_in_two_over_winning_a_rook(self):
        board = chess.Board('3r1qk1/p1r1R2p/Bp4p1/3b4/3b4/P1B4P/5PP1/3QR1K1 b - - 1 27')
        moves = [board.parse_san(m) for m in ('Rxe7', 'Qxf2+')]
        before = board.fen(), list(board.move_stack)
        # Both Kh2 and Kh1 are met with Qxg2#.
        for b, ms in ((board, moves), (board.mirror(), [
                chess.Move(chess.square_mirror(m.from_square), chess.square_mirror(m.to_square))
                for m in moves])):
            choices = play.adjust('tal', b, ms, [.93, .07], None)
            self.assertGreater(choices[1] / sum(choices), .95)
            self.assertGreater(choices[0], 0.)
            self.assertEqual(play.adjust('tal', b, ms, [1., 0.], None)[1], 0.)
            self.assertEqual(choices, play.adjust('tal', b, ms, [.93, .07], None, control='rapid'))
            for name in ('tal', 'hikaru'):
                quick = play.adjust(name, b, ms, [.93, .07], None, control='bullet')
                self.assertLess(quick[1], quick[0])
        self.assertEqual((board.fen(), board.move_stack), before)
        # Remove the bishop protecting g2 and the same check no longer forces mate.
        board.remove_piece_at(chess.D5)
        board.push(moves[1])
        self.assertIsNone(tal_rapid.forcing_result(board))

    def test_mating_combination_still_allows_human_misses(self):
        board = chess.Board('3r1qk1/p1r1R2p/Bp4p1/3b4/3b4/P1B4P/5PP1/3QR1K1 b - - 1 27')
        moves = [board.parse_san(m) for m in ('Rxe7', 'Qxf2+', 'Bxf2+')]
        for name in ('tal', 'hikaru'):
            probabilities = []
            for clock in (35., 3.):
                weights = play.adjust(name, board, moves, [.36, .3, .34], clock, control='bullet')
                self.assertTrue(all(w > 0 for w in weights))
                probabilities.append(weights[1] / sum(weights))
            self.assertGreater(probabilities[0], .8)
            self.assertGreater(probabilities[0], probabilities[1] + .15)
            self.assertLess(probabilities[0], 1.)

    def test_cashing_in_a_fork_and_a_hanging_queen(self):
        for fen, good, other in (
            ('4k3/8/8/4q3/8/8/PP1R4/6K1 b - - 2 23','Qe1+','Qg5+'),
            ('4k3/8/p7/8/2q5/8/P4N2/2R3K1 w - - 0 34','Rxc4','Re1+')):
            b = chess.Board(fen)
            moves = [b.parse_san(m) for m in (good, other)]
            for clock in (35., 3.):
                w = play.tactical_focus(b,moves,[.4,.6],{0,1},set(),clock,
                                        bullet=True,tal_rapid=False)
                self.assertGreater(w[0],.5)
                self.assertGreater(w[1],0.)
                self.assertAlmostEqual(sum(w),1.)
                self.assertFalse(b.move_stack)

    def test_equal_trade_and_quiet_choices_get_no_new_bias(self):
        b = chess.Board('b1r5/p1r2pkp/4p1p1/2P5/1n2B3/2R2N2/P4PPP/2R3K1 w - - 6 31')
        # Treating Rxa8 as a free bishop would crowd out Tal's Nxa2.
        b.push_san('Bxa8')
        ms = [b.parse_san(m) for m in ('Rxa8', 'Nxa2')]
        self.assertEqual(play.tactical_focus(b, ms, [.3, .7], {0, 1}, set(), None,
                         bullet=False, tal_rapid=True), [.3, .7])
        b = line('e4 f6 d4 e5 dxe5 fxe5')
        ms = [b.parse_san(m) for m in ('Qh5+', 'Bc4', 'Nc3')]
        state = b.fen(), list(b.move_stack)
        w = [.45,.44,.11]
        self.assertEqual(play.tactical_focus(b,ms,w,{0,1,2},set(),35,
                         bullet=True,tal_rapid=False),w)
        self.assertEqual((b.fen(),b.move_stack),state)

    def test_bullet_defense_leaves_more_room_for_a_rushed_miss(self):
        b = chess.Board('5Q2/p7/1p2p1p1/7k/3PPR2/2r5/P3q1PK/8 b - - 20 47')
        ms = [b.parse_san(m) for m in ('Qe1', 'g5')]
        chance = []
        for seconds in (35, 3):
            w = play.tactical_focus(b,ms,[.6,.4],{0,1},set(),seconds,
                                    bullet=True,tal_rapid=False)
            chance.append(w[1]/sum(w))
        self.assertTrue(0 < chance[0] < chance[1] < .4)
        self.assertEqual(play.tactical_focus(b,ms,[0.,1.],{1},set(),35,
                         bullet=True,tal_rapid=False),[0.,1.])

    def test_tal_rare_immediate_mate_and_zero_support(self):
        board = chess.Board(BACK_RANK)
        moves = [board.parse_san(s) for s in ('Re8#', 'Re7', 'Rd1')]
        weights = play.adjust('tal', board, moves, [.0001, .9999, 0.], None)
        self.assertEqual(weights[0] / sum(weights), 1.)
        self.assertEqual(weights[2], 0.)
        self.assertEqual(weights[1], 0.)

    def test_counterplay_mate_outweighs_first_material_fork(self):
        board = chess.Board('8/6Q1/3b4/1n2r3/8/2q5/7k/3K2R1 b - - 0 1')
        state = board.fen(), list(board.move_stack)
        self.assertFalse(play.allows_mate(board))
        for san, expected in [('Qd4+', 'fork'), ('Qd3+', 'mate')]:
            board.push_san(san)
            self.assertEqual(tal_rapid.forcing_result(board), expected)
            board.pop()
        self.assertEqual(tal_rapid.counterplay(board, 0), 'mate')
        self.assertEqual((board.fen(), board.move_stack), state)

    def test_proven_short_mate_can_override_material_risk_labels(self):
        board = chess.Board('1k6/pb2n3/1p6/5p2/1R1n1P2/P2pp1P1/2r3BP/2BR1K2 w - - 0 28')
        moves = [board.parse_san(s) for s in ('Bxb7', 'Rxd4', 'Bxe3', 'Rxd3')]
        state = board.fen(), list(board.move_stack)
        w = play.avoid_proven_mate(board, moves, [.64, .25, .08, .03], [.64, .25, .08, .03])
        self.assertEqual(w[2:], [0., 0.])
        self.assertGreater(w[0], w[1])
        self.assertAlmostEqual(sum(w), 1.)
        self.assertEqual((board.fen(), board.move_stack), state)

    def test_proven_short_mate_restores_supported_escape_only(self):
        board = chess.Board('r4k1r/pp2Rppp/6q1/2BQ4/8/8/PP3PPP/4R1K1 b - - 0 23')
        moves = [board.parse_san(s) for s in ('Kg8', 'Qe6', 'Qxg2+', 'h5')]
        state = board.fen(), list(board.move_stack)
        w = play.avoid_proven_mate(board, moves, [.5, .01, .03, .46], [1., 0., 0., 0.])
        self.assertEqual(w[0], 0.)
        self.assertEqual(w[3], 0.)
        self.assertAlmostEqual(w[1], .25)
        self.assertAlmostEqual(w[2], .75)
        # No invented policy support, even when the only supported line loses.
        self.assertEqual(play.avoid_proven_mate(board, moves, [1., 0., 0., 0.], [1., 0., 0., 0.]),
                         [1., 0., 0., 0.])
        self.assertEqual((board.fen(), board.move_stack), state)

    def test_tal_rejects_mating_net_despite_tempting_pawn_threat(self):
        board = chess.Board('5Q2/p7/1p2p1p1/7k/3PPR2/2r5/P3q1PK/8 b - - 20 47')
        moves = [board.parse_san(m) for m in ('Qe1', 'g5')]
        weights = play.adjust('tal', board, moves, [.6, .4], None)
        self.assertLess(weights[1], .01 * weights[0])
        board.push(moves[1])
        self.assertFalse(play.allows_mate(board))
        board.push_san('Qh8+')
        self.assertEqual(tal_rapid.forcing_result(board), 'mate')

    def test_tal_counts_material_before_a_queen_fork(self):
        board = chess.Board('4k3/8/8/4q3/8/3R4/PP6/6K1 w - - 1 23')
        moves = [board.parse_san(m) for m in ('a3', 'Rd2')]
        weights = play.adjust('tal', board, moves, [.5, .5], None)
        self.assertLess(weights[1], weights[0] / 10)
        board.push(moves[1])
        board.push_san('Qe1+')
        before = board.fen(), list(board.move_stack)
        self.assertEqual(tal_rapid.forcing_result(board), 'fork')
        self.assertIsNone(tal_rapid.forcing_result(board, credit=5))
        self.assertEqual((board.fen(), board.move_stack), before)

    def test_tal_keeps_the_rook_to_stop_a_passer(self):
        board = chess.Board('8/1k6/3K4/1r1N4/2R5/1p2P3/8/8 w - - 0 73')
        # 73.Rb4 Rxb4 74.Nxb4 b2 and the knight cannot stop b1=Q.
        for b, choices in ((board, ('Rc1', 'Rb4')), (board.mirror(), ('Rc8', 'Rb5'))):
            moves = [b.parse_san(m) for m in choices]
            weights = play.adjust('tal', b, moves, [.5, .5], None, control='rapid')
            self.assertLess(weights[1], weights[0] / 10)
            b.push(moves[1])
            before = b.fen(), list(b.move_stack)
            self.assertTrue(tal_rapid.loses_blockade(b))
            self.assertEqual((b.fen(), b.move_stack), before)
        # The very same trade is playable when the king can cover b1 via c2.
        nearby = chess.Board('8/1k6/8/1r1N4/2R5/1p2P3/3K4/8 w - - 0 73')
        nearby.push_san('Rb4')
        self.assertFalse(tal_rapid.loses_blockade(nearby))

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
        (a, b, draw, zero), eligible = play.finishes(board, moves, [2., 1., 1., 0.], 2.)
        self.assertFalse(eligible)
        self.assertEqual(a / b, 2.)
        self.assertGreater(b, 1.)
        self.assertEqual(draw, 0.)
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
        self.assertLess(play.finishes(board, moves, [.5, .5], 3)[0][0], .1)
        # No verified alternative in the plausible choices.
        self.assertEqual(play.finishes(board, moves, [.999, .001], 3)[0], [.999, .001])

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
                (danger, safer), risky = tactics.exchange_weights(b, ms, [.55, .45], player="tal")
                self.assertIn(0, risky)
                self.assertLess(danger, safer / 2)
                self.assertEqual(tactics.exchange_weights(b, ms, [.98, .02], player="tal")[0], [.98, .02])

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
        guarded, risky = tactics.exchange_weights(board, moves, weights, player="hikaru")
        self.assertIn(2, risky)
        self.assertLess(guarded[2], weights[2])
        result = play.adjust("hikaru", board, moves, weights, 40)
        self.assertLess(result[0], weights[0])
        self.assertGreater(result[1], weights[1])
        self.assertEqual(result[2], guarded[2])
        self.assertEqual(result[3:], [0., 0.])
        self.assertAlmostEqual(sum(result[:2]), sum(guarded[:2]))
        self.assertEqual(play.adjust("hikaru", board, moves, [.96, .04, 0, 0, 0], 40),
                         [.96, .04, 0, 0, 0])
        recapture = line('e4 c5 Nf3 d6 d4 cxd4')
        ms = [recapture.parse_san(s) for s in ('Nxd4', 'Qxd4')]
        self.assertEqual(play.adjust("hikaru", recapture, ms, [.7, .3], 40), [.7, .3])

    def test_same_choices_different_plans(self):
        board = line('e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Be3 e5 Nb3 Be6 f3 Nbd7 Qd2 b5 g4 h6')
        moves = [board.parse_san(m) for m in ('Nd5', 'Bg2')]
        # Nd5 threatens f6 near the king. Bg2 uses the route opened by g4.
        for name, preferred in [('tal', 0), ('hikaru', 1)]:
            weights = play.adjust(name, board, moves, [.5, .5], 40)
            share = weights[preferred] / sum(weights)
            self.assertGreater(share, .58)
            self.assertLess(share, .75)
            # A minority preference should gain support without becoming mandatory.
            prior = [.7, .7]
            prior[preferred] = .3
            weights = play.adjust(name, board, moves, prior, 40)
            self.assertGreater(weights[preferred] / sum(weights), .35)

    def test_marginal_move_needs_a_plan_and_bullet_can_rush_a_defense(self):
        board = chess.Board('4k3/p7/8/8/8/8/PP3Q2/4K3 w - - 0 42')
        moves = [board.parse_san(s) for s in ('Qf3', 'Qg2', 'a3')]
        for name in ('tal', 'hikaru'):
            scores = play.adjust(name, board, moves, [.72, .23, .05], 40)
            self.assertLess(scores[2], .03)
            # Tal now favors the higher-confidence retreat even when both
            # moves are quiet. Bullet retains the original ratio.
            if name == 'tal':
                self.assertGreater(scores[0] / scores[1], .72 / .23)
                scores = play.adjust(name, board, moves, [.72, .23, .05], 40, control='bullet')
            self.assertAlmostEqual(scores[0] / scores[1], .72 / .23)
            self.assertAlmostEqual(sum(scores), 1.)
        board = chess.Board('4k3/p7/8/8/4n3/8/PP3Q2/4K3 w - - 0 42')
        normal = play.adjust('hikaru', board, moves, [.72, .23, .05], 40)
        quick = play.adjust('hikaru', board, moves, [.72, .23, .05], 2)
        # Both queen retreats defend against the knight. Rushing can
        # favor the second escape. Ignoring the attack still gets no boost.
        rapid = play.adjust('hikaru', board, moves, [.72, .23, .05], 2, control='rapid')
        self.assertLess(rapid[1], normal[1])
        self.assertGreater(quick[1], normal[1])
        self.assertEqual(quick[2], rapid[2])

    def test_bullet_scramble_carries_over_after_exchanges(self):
        board = line('e4 e5 Nf3 Nc6 Bb5 a6 Bxc6 dxc6 Nxe5 Qd4 Nf3 Qxe4+ Qe2 Qxe2+ Kxe2 Nf6')
        self.assertGreater(play.scramble_pressure(board, 40), .5)
        self.assertEqual(play.scramble_pressure(board.copy(stack=False), 40), 0.)
        self.assertEqual(play.scramble_pressure(board, None), play.scramble_pressure(board, 40))
        self.assertEqual(play.scramble_pressure(board, 0), 1.)
        before = board.fen(), list(board.move_stack)
        moves = [board.parse_san(m) for m in ('Nc3', 'd4', 'Ke1')]
        prior = [.65, .3, .05]
        rapid = play.adjust('hikaru', board, moves, prior, 40, control='rapid')
        bullet = play.adjust('hikaru', board, moves, prior, 40, control='bullet')
        self.assertGreater(bullet[1], rapid[1])
        self.assertLess(bullet[2], rapid[2])
        with patch.object(play, 'scramble_pressure', side_effect=AssertionError('Hikaru only')):
            tal = play.adjust('tal', board, moves, prior, 40, control='bullet')
            focused = play.adjust('tal', board, moves, prior, 40, control='rapid')
        self.assertGreater(focused[0], tal[0])
        self.assertLess(focused[2], tal[2])
        self.assertEqual((board.fen(), board.move_stack), before)

    def test_bullet_urgency_limits_the_extra_weight_to_credible_ideas(self):
        board = line('e4 e5 Nf3 Nc6 Bc4 Bc5 O-O d6 d3 Nf6 Bg5 O-O')
        moves = [board.parse_san(m) for m in ('Nc3', 'd4', 'Bc1', 'a3', 'Bxf7+', 'b4', 'h3')]
        prior = [.64, .15, .08, .08, .04, .01, 0.]

        def choose(clock, control):
            return play.adjust('hikaru', board, moves, prior, clock, control=control)

        self.assertEqual(choose(40, 'rapid'), choose(40, 'bullet'))
        quick, base = choose(2, 'bullet'), choose(2, 'rapid')
        # d4 attacks the bishop. No extra support for the return to c1,
        # a waiting move, an exposed bishop, a fringe threat or an absent move.
        self.assertGreater(quick[1], base[1] + .1)
        self.assertTrue(all(quick[i] <= base[i] for i in range(2, len(moves))))
        self.assertEqual(quick[4], base[4])
        self.assertEqual(quick[6], 0.)
        self.assertAlmostEqual(sum(quick), sum(base))
        self.assertGreater(quick[0], quick[1])

    def test_missed_rook_fork_in_bullet_self_play(self):
        # After 21.Qb6, taking the bishop overlooks ...Rc6, forking queen
        # and bishop. The exchange sequence can distract even with time left.
        board = line('d4 d5 c4 c6 cxd5 cxd5 Bf4 a6 Nc3 Nf6 Nf3 Nc6 e3 Bf5 Be2 e6 '
                     'Qb3 Na5 Qa4+ Nc6 Ne5 Qc8 Nxc6 bxc6 O-O Be7 Rfc1 Nd7 e4 dxe4 '
                     'd5 exd5 Nxd5 cxd5 Rxc8+ Rxc8 Qxa6 O-O Bd6 Nb8 Qb6')
        moves = [board.parse_san(m) for m in ('Rc6', 'Bxd6', 'Nd7')]
        prior = [.73, .23, .04]
        rapid = play.adjust('hikaru', board, moves, prior, 40, control='rapid')
        bullet = play.adjust('hikaru', board, moves, prior, 40, control='bullet')
        self.assertGreater(bullet[1] / sum(bullet), rapid[1] / sum(rapid) + .05)
        self.assertGreater(bullet[0], bullet[1])
        self.assertAlmostEqual(sum(rapid), sum(bullet))

    def test_bullet_preserves_obvious_replies_even_at_zero(self):
        board = line('e4 e5 Nf3 Nc6 Bc4 Bc5 O-O d6 d3 Nf6 Bg5 h6 Bxf6')
        moves = [board.parse_san(m) for m in ('Qxf6', 'gxf6')]
        self.assertEqual(play.adjust('hikaru', board, moves, [.72, .28], 0), [.72, .28])
        board.push(moves[0])
        moves = [board.parse_san(m) for m in ('Nc3', 'd4')]
        self.assertEqual(play.adjust('hikaru', board, moves, [.94, .06], 0), [.94, .06])

    def test_tail_queen_retreat_from_v45_game(self):
        board = chess.Board('2r2r2/pk1nqp2/1p2p3/3pP1N1/3P2QP/P2P4/3K1P2/R6R w - - 1 23')
        moves = [board.parse_san(s) for s in ('Qd1', 'Rhc1', 'f4', 'h5')]
        for name in ('tal', 'hikaru'):
            scores = play.adjust(name, board, moves, [.001, .2, .5, .299], 30)
            self.assertEqual(scores[0], 0.)
            self.assertTrue(all(w > 0 for w in scores[1:]))

    def test_reversal_is_not_preparation_but_an_attacked_piece_can_return(self):
        board = line('e4 e5 Nf3 Nc6 Bc4 Bc5 O-O d6 d3 Nf6 Bg5 O-O')
        moves = [board.parse_san(s) for s in ('Bc1', 'Nc3')]
        self.assertEqual(row(board, 'hikaru', 'Bc1')['opened_route'], 0.)
        self.assertEqual(plans.ideas(board, moves, [0], play.recent(board))[0], 'reversal')
        for name in ('tal', 'hikaru'):
            retreat, develop = play.adjust(name, board, moves, [.35, .65], 30)
            self.assertLess(retreat, .20 * develop)
        board.pop()
        board.push_san('h6')
        self.assertEqual(plans.ideas(board, moves, [0], play.recent(board))[0], 'defense')

    def test_forcing_sacrifice_needs_a_real_follow_up(self):
        board = chess.Board('1r4k1/2qpn1pp/p1p1pr2/2b5/2P2P2/3B4/PP4PP/R1BQ1R1K w - - 2 20')
        board.push_san('Bxh7+')
        board.push_san('Kxh7')
        self.assertTrue(tactics.compensation(board, 2, True))
        board.push_san('Qh5+')
        self.assertTrue(plans.forcing_check(board))
        board = chess.Board('4k3/8/8/8/8/8/8/R3K3 w - - 0 42')
        self.assertTrue(board.gives_check(board.parse_san('Ra8+')))
        self.assertFalse(tactics.compensation(board, 2, True))

    def test_pin_and_discovered_threat(self):
        pinned = chess.Board('4k3/4n3/8/5Q2/8/8/8/K3R3 b - - 0 30')
        self.assertFalse(plans.threats(pinned, chess.BLACK))
        board = chess.Board('6k1/8/q7/8/B7/8/8/R5K1 w - - 0 32')
        moves = [board.parse_san('Bb3+')]
        self.assertEqual(plans.ideas(board, moves, [0], [])[0], 'fork')

    def test_tal_preserves_a_supported_rook_offer(self):
        board = chess.Board('5kr1/3p1p2/p7/2PPQ3/3P4/6P1/p4PK1/1q5R w - - 2 39')
        moves = [board.parse_san(s) for s in ('Rh8', 'Rxb1')]
        guarded, risky = tactics.exchange_weights(board, moves, [.08, .92], player='tal')
        self.assertIn(0, risky)
        adjusted = play.adjust('tal', board, moves, [.08, .92], None)
        self.assertGreater(adjusted[0], guarded[0])
        self.assertLess(adjusted[0], adjusted[1])

    @patch.dict(os.environ, {'TOBY_DIR': 'fixture'})
    def test_tal_rapid_budget_uses_observed_clock(self):
        with patch('profiles.toby.Toby') as worker, ExitStack() as stack:
            players = Players(stack)
            board = chess.Board(BACK_RANK)
            n = board.legal_moves.count()
            worker.return_value.predict.return_value = [1/n]*n
            think = players.pick('tal', board, clock=180)[1]['think']
            self.assertGreater(think, 0)
            self.assertLessEqual(think, 12.)
            for clock in (None, 0., .1):
                self.assertEqual(players.pick('tal', board, clock=clock)[1]['think'], 0.)

    def test_cooperative_acceptance_does_not_preserve_a_clean_piece_gift(self):
        board = chess.Board('rn1q1bnr/pb1pkp1Q/7p/1pp1p1p1/5P1P/2N1P3/PPPPN1PR/R1B1KB2 b Q - 1 9')
        moves = [board.parse_san(s) for s in ('Be4', 'Rxh7')]
        original = board.fen()
        board.push(moves[0])
        for san, expected in [('Nxe4', True), ('Qxe4', False)]:
            reply = board.parse_san(san)
            debt = tactics.gain(board, reply)
            board.push(reply)
            queens = board.queens & board.occupied_co[not board.turn]
            follows = any(board.generate_legal_captures(to_mask=queens)) or tactics.has_follow_up(board)
            self.assertEqual(follows, expected)
            if not follows:
                self.assertEqual(debt - tactics.recovery(board, debt), 3)
            board.pop()
        self.assertTrue(tactics.forcing_offer(board, chess.E4))
        self.assertFalse(tactics.forcing_offer(board, chess.E4, strict=True))
        board.pop()
        (gift, safe), risky = tactics.exchange_weights(board, moves, [.20, .80], player='hikaru')
        self.assertEqual(risky, {0})
        self.assertLess(gift, .06)
        self.assertEqual(safe, .80)
        self.assertEqual(board.fen(), original)

    def test_hikaru_keeps_rook_deflection_but_does_not_promote_it(self):
        board = chess.Board('2k5/1p1r4/p1p1p3/Q2pBn2/8/8/PPP2q2/1K5R b - - 8 32')
        moves = [board.parse_san(s) for s in ('Rh7', 'Rd8')]
        (offer, quiet), risky = tactics.exchange_weights(board, moves, [.33, .67], player="hikaru")
        self.assertIn(0, risky)
        self.assertGreater(offer, .25)
        self.assertLess(offer, .33)
        self.assertEqual(quiet, .67)

    def test_queen_deflection_and_unrelated_loose_rook(self):
        board = chess.Board('3r3k/2Rn2p1/4p2p/1P2q3/p4r1P/P4BQ1/6PK/3R4 w - - 2 36')
        board.push_san('Rc4')
        self.assertTrue(tactics.forcing_offer(board, chess.C4))
        board.push_san('Rxc4')
        self.assertTrue(board.is_legal(board.parse_san('Qxe5')))
        board = chess.Board('6k1/p7/8/8/8/1n6/P7/R5K1 w - - 0 42')
        moves = [board.parse_san(m) for m in ('a3', 'Rb1')]
        (gift, safe), risky = tactics.exchange_weights(board, moves, [.3, .7], player='hikaru')
        self.assertIn(0, risky)
        self.assertLess(gift, .1 * safe)

    def test_hikaru_clock_interpolation_preserves_real_zero(self):
        self.assertEqual(play.bullet_clocks(0, None, None), (60., 60.))
        self.assertEqual(play.bullet_clocks(125, None, None), (9.6, 5.1))
        self.assertEqual(play.bullet_clocks(125, 0., None), (0., 5.1))
        self.assertEqual(play.bullet_clocks(125, None, 0.), (9.6, 0.))
        self.assertEqual(play.bullet_clocks(210, None, None), (5., 2.3))
        self.assertEqual(play.bullet_clocks(210, 14., 16.), (14., 16.))
        self.assertAlmostEqual(play.bullet_clocks(120, None, None)[0], 11.175)

    @patch.dict(os.environ, {'TOBY_DIR': 'fixture'})
    def test_clock_estimates_only_for_one_minute_bullet(self):
        with patch('profiles.toby.Toby') as worker, ExitStack() as stack:
            players = Players(stack)
            board = chess.Board(BACK_RANK)
            predict = worker.return_value.predict
            n = board.legal_moves.count()
            predict.return_value = [1/n]*n
            for profile, options in [('tal', {}),
                                     ('hiraku', dict(base=120)),
                                     ('hiraku', dict(increment=1)),
                                     ('hiraku', dict(control='rapid'))]:
                players._distribution(profile, board, **options)
                self.assertEqual(predict.call_args.args[3:], (None, None))
            players._distribution('hiraku', board)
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
                players.pick('hiraku', chess.Board())
                self.assertEqual([call.args[0] for call in adjust.call_args_list], ['tal', 'hikaru'])
                self.assertEqual(predict.call_count, 2)
                adjust.reset_mock()
                predict.reset_mock()
                for profile, target, control in [('tal', 2720, 'rapid'), ('hiraku', 3200, 'bullet')]:
                    req = Request(fen=BACK_RANK, personality=profile, target_elo=target)
                    reply = players.reply(req, board, Response(), 'test', control)
                    self.assertEqual(reply['gameplay'], play.TAL_RAPID_VERSION if profile == 'tal' else play.VERSION)
                    self.assertTrue(board.is_legal(chess.Move.from_uci(reply['uci'])))
                self.assertEqual([c.kwargs['control'] for c in adjust.call_args_list], ['rapid', 'bullet'])
                self.assertEqual(adjust.call_count, 2)
                self.assertEqual(predict.call_count, 2)

    @unittest.skipUnless(os.getenv('TOBY_DIR'), 'Needs installed Toby')
    def test_tactical_prior_with_real_network(self):
        board = chess.Board('3r1qk1/p1r1R2p/Bp4p1/3b4/3b4/P1B4P/5PP1/3QR1K1 b - - 1 27')
        with ExitStack() as stack:
            players = Players(stack)
            chances = []
            for clock in (35., 3.):
                with patch.object(play, 'tactical_focus', wraps=play.tactical_focus) as focus:
                    moves, weights, _ = players._distribution('hiraku', board, clock=clock,
                        control='bullet', opponent_clock=clock)
                    before = focus.call_args.args[2]
                i = moves.index(board.parse_san('Qxf2+'))
                chances.append(weights[i] / sum(weights))
                self.assertGreater(chances[-1], before[i] / sum(before))
                self.assertEqual([w > 0 for w in weights], [w > 0 for w in before])
                print('verified tactical focus', clock, before[i] / sum(before), chances[-1])
            self.assertTrue(0 < chances[1] < chances[0] < 1.)

    @unittest.skipUnless(os.getenv('TOBY_DIR'), 'Needs installed Toby')
    def test_network_mate_probabilities(self):
        with ExitStack() as stack:
            players = Players(stack)
            for tag, name, clock in [('tal', 'tal', None), ('hiraku', 'hikaru', 3.)]:
                for fen in (BACK_RANK, CORNER, '7k/8/6K1/8/8/8/8/R7 w - - 0 42'):
                    board = chess.Board(fen)
                    with patch.object(play, "adjust", wraps=play.adjust) as adjust:
                        moves, new, _ = players._distribution(tag, board, clock=clock,
                            opponent_clock=5 if clock else None)
                        old = adjust.call_args.args[3]
                    mates = [i for i, move in enumerate(moves) if board.san(move).endswith('#')]
                    before, after = [sum(w[i] for i in mates)/sum(w) for w in (old, new)]
                    print('extension mate probability', name, fen, round(before, 4), round(after, 4))
                    self.assertGreaterEqual(after, before)
                    self.assertAlmostEqual(after, 1.)
