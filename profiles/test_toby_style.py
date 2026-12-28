"""Deployment contracts for frozen Toby policy adapters and exact replies."""
from contextlib import ExitStack
import os
import unittest
from unittest.mock import patch

import chess
import numpy as np

from . import extension_play, prepared, toby_style
from fastapi import Response
from .practice_http import Request
from .players import Players
from .isolated_board import PracticeGames, RevisionRequest, HumanMoveRequest

MIDDLE = '1rbq1r2/5pkp/p1n1p1p1/1pnpP3/8/P1N2N2/1PPQBPPP/3RR1K1 w - - 3 16'


def line(sequence):
    board = chess.Board()
    for san in sequence.split():
        board.push_san(san)
    return board


class StyleTests(unittest.TestCase):
    def test_bounded_order_invariant_and_distinct(self):
        board = chess.Board(MIDDLE)
        original = board.fen()
        moves = list(board.legal_moves)
        probs = np.arange(len(moves), dtype=float)
        probs /= probs.sum()
        heads = toby_style.load_heads()
        results = []
        for name in ('tal', 'hikaru'):
            for clock in (None, 2, 45):
                args = (clock, 'rapid', heads[name])
                weights = toby_style.weights(board, moves, probs, *args)
                self.assertEqual(weights[0], 0.)
                self.assertTrue(np.all(np.isfinite(weights)))
                self.assertLessEqual(np.abs(np.log(weights[1:]/probs[1:])).max(), toby_style.LIMIT)
                reverse = toby_style.weights(board, moves[::-1], probs[::-1], *args)
                np.testing.assert_allclose(weights, reverse[::-1], atol=1e-10)
            results.append(weights)
        self.assertFalse(np.allclose(*results))
        self.assertEqual(board.fen(), original)

    def test_early_policy_and_forced_reply_unchanged(self):
        for board in (chess.Board(), chess.Board('7k/8/6K1/8/8/8/8/7R b - - 0 42')):
            moves = list(board.legal_moves)
            p = [1/len(moves)] * len(moves)
            np.testing.assert_allclose(toby_style.weights(board, moves, p, 5, 'bullet', None),
                                       np.asarray(p)**(1/1.2))

    @patch.dict(os.environ, {'TOBY_DIR':'fixture'})
    def test_short_clock_budget(self):
        with patch('profiles.toby.Toby') as worker, ExitStack() as stack:
            players = Players(stack)
            board = chess.Board(MIDDLE)
            n = board.legal_moves.count()
            worker.return_value.predict.return_value = [1/n]*n
            _, short = players.pick('hiraku', board, clock=2)
            _, normal = players.pick('hiraku', board, clock=45)
            self.assertLessEqual(short['think'], .08)
            self.assertGreater(normal['think'], short['think'])

    @patch.dict(os.environ, {'TOBY_DIR':'fixture'})
    def test_uses_live_toby_policy_and_correct_head(self):
        with patch('profiles.toby.Toby') as worker, ExitStack() as stack:
            players = Players(stack)
            board = chess.Board(MIDDLE)
            for tag, name in (('hiraku','hikaru'), ('tal','tal')):
                n = board.legal_moves.count()
                p = [1/n]*n
                worker.return_value.predict.return_value = p
                moves, weights, count = players._distribution(tag, board, clock=5)
                control = 'rapid' if tag=='tal' else 'bullet'
                expected = toby_style.weights(board, moves, p, 5 if name == "hikaru" else None, control, players.heads[name])
                expected = extension_play.adjust(name, board, moves, expected, 5 if name == "hikaru" else None)
                self.assertEqual(weights, expected)
                self.assertEqual(count, 0)
                self.assertEqual(players.pick(tag, board)[1]['adapter'], toby_style.VERSION)


class PreparationTests(unittest.TestCase):
    @patch.dict(os.environ, {'TOBY_DIR':'fixture'})
    def test_planned_book_replies_for_both_profiles(self):
        with patch('profiles.toby.Toby') as worker, ExitStack() as stack:
            players = Players(stack)
            for profile, base in (('tal', 600), ('hiraku', 60)):
                board = line('e4')
                players.bullet.busy.set()
                self.assertIsNone(players.plan_reply(profile, board, None, base, None))
                players.bullet.busy.clear()
                plan = players.plan_reply(profile, board, None, base, None)
                self.assertEqual((plan.trigger, plan.reason), ('c7c5', 'opening'))
                self.assertEqual(board.ply(), 1)
                board.push_san('e5')
                self.assertIsNone(plan.match(board))
                board.pop()
                board.push_san('c5')
                self.assertIn(plan.match(board), board.legal_moves)
                board.halfmove_clock += 1
                self.assertIsNone(plan.match(board))
            worker.return_value.predict.assert_not_called()

    @patch.dict(os.environ, {'TOBY_DIR':'fixture'})
    def test_conditional_plan_samples_the_selected_player(self):
        with patch('profiles.toby.Toby'), ExitStack() as stack:
            players = Players(stack)
            board = line('e4 c5 Nf3 d6 d4')
            after = board.copy()
            after.push_san('cxd4')
            choices = [after.parse_san(m) for m in ('Nxd4', 'Qxd4')]
            with patch.object(players, '_distribution', return_value=(choices, [.8, .2], 0)) as policy, \
                    patch('profiles.players.random.choices', return_value=choices[1:]) as pick:
                plan = players.plan_reply('tal', board, None, 600, None)
                self.assertEqual(plan.match(after), choices[1])
                self.assertEqual(policy.call_args.args[0], 'tal')
                self.assertTrue(policy.call_args.kwargs['speculative'])
                pick.assert_called_once_with(choices, weights=[.8, .2])

    def test_additional_triggers_restore_position(self):
        board = chess.Board('7k/8/6K1/8/8/8/8/R7 w - - 0 42')
        original = board.fen()
        move, why = prepared.tactical_trigger(board)
        self.assertEqual(why, 'forcing check')
        self.assertTrue(board.gives_check(move))
        self.assertEqual(board.fen(), original)
        board = chess.Board('4k3/8/8/4q3/3P4/8/8/4K3 w - - 0 22')
        self.assertEqual(prepared.tactical_trigger(board), (board.parse_san('dxe5+'), 'loose piece'))


    @patch.dict(os.environ, {'TOBY_DIR':'fixture'})
    def test_exact_book_recapture_and_busy_skip(self):
        with patch('profiles.toby.Toby') as worker, ExitStack() as stack:
            players = Players(stack)
            self.assertIsNone(players.prepare(line('e4'), 50))
            board = line('e4 c5 Nf3 d6 d4')
            players.bullet.busy.set()
            self.assertIsNone(players.prepare(board, 50))
            players.bullet.busy.clear()
            plan = players.prepare(board, 50)
            self.assertEqual((plan.trigger, plan.reply), ('c5d4', 'f3d4'))
            self.assertEqual(len(board.move_stack), 5)
            board.push_san('Nf6')
            self.assertIsNone(plan.match(board))
            board.pop()
            board.push_san('cxd4')
            self.assertEqual(plan.match(board), board.parse_san('Nxd4'))
            self.assertIsNone(prepared.verify(board, board.peek(), 'exchange', board.parse_san('Nxd4'), .3, 5))
            worker.return_value.predict.assert_not_called()

    @patch.dict(os.environ, {'TOBY_DIR':'fixture'})
    def test_paired_clock_and_coalescing(self):
        with patch('profiles.toby.Toby') as worker, ExitStack() as stack:
            players = Players(stack)
            board = chess.Board(MIDDLE)
            n = board.legal_moves.count()
            predict = worker.return_value.predict
            predict.return_value = [1/n]*n
            keys = []
            with patch.object(players.bullet, 'run', wraps=players.bullet.run) as run:
                for other in (0, 12345, None):
                    req = Request(fen=MIDDLE, personality='hiraku', target_elo=3200,
                                  clock_ms=3400, opponent_clock_ms=other)
                    players.reply(req, board, Response(), 'test', 'bullet')
                    keys.append(run.call_args.args[0])
                    actual = None if other is None else other/1000
                    self.assertEqual(keys[-1][-2], actual)
                    self.assertEqual(predict.call_args.args[2:],
                                     (60, *extension_play.bullet_clocks(board.ply(), 3.4, actual)))
            self.assertEqual(len(set(keys)), 3)

    @patch.dict(os.environ, {'TOBY_DIR':'fixture'})
    def test_only_legal_move_bypasses_busy_model(self):
        with patch('profiles.toby.Toby') as worker, ExitStack() as stack:
            players = Players(stack)
            board = chess.Board('7k/8/6K1/8/8/8/8/7R b - - 0 42')
            with patch.object(players.bullet, 'run', side_effect=AssertionError('queued')):
                req = Request(fen=board.fen(), personality='hiraku', target_elo=3200, clock_ms=200)
                answer = players.reply(req, board, Response(), 'test', 'bullet')
            self.assertEqual(answer['uci'], 'h8g8')
            self.assertTrue(answer['forced'])
            self.assertFalse(answer['toby_used'])
            self.assertEqual(answer['src'], 'forced')
            worker.return_value.predict.assert_not_called()

    def test_pawn_race_under_pressure(self):
        board = chess.Board('7k/8/P7/8/8/8/2p4K/8 w - - 0 50')
        self.assertIsNone(prepared.anticipate(board, 40))
        trigger, kind = prepared.anticipate(board, 3)
        board.push(trigger)
        plan = prepared.verify(board, trigger, kind, board.parse_uci('c2c1q'), .96, 3)
        self.assertIsNone(plan)  # The opponent promotes immediately.
        board = chess.Board('7k/8/8/1P6/8/8/2p4K/8 w - - 0 50')
        trigger, kind = prepared.anticipate(board, 3)
        board.push(trigger)
        plan = prepared.verify(board, trigger, kind, board.parse_uci('c2c1q'), .96, 3)
        self.assertEqual(plan.reason, 'pawn race')

    def test_lone_king_pawn_chase(self):
        board = chess.Board('7k/2P5/8/8/8/8/8/K7 b - - 0 41')
        # Both g7 and g8 approach c8. Avoid guessing between them.
        self.assertIsNone(prepared.anticipate(board, 2))
        board = chess.Board('8/2P5/8/8/8/7k/8/K7 b - - 0 41')
        trigger, kind = prepared.anticipate(board, 2)
        self.assertEqual(trigger.uci(), 'h3g4')
        board.push(trigger)
        plan = prepared.verify(board, trigger, kind, board.parse_uci('c7c8q'), .96, 2)
        self.assertEqual(plan.reason, 'pawn race')

    def test_no_hanging_queen(self):
        board = chess.Board('3q2k1/8/5n2/3P4/8/8/8/3Q2K1 b - - 0 24')
        # After ...Nxd5 the queen cannot safely recapture if defended by ...Qxd5.
        board.push_san('Nxd5')
        self.assertIsNone(prepared.verify(board, board.peek(), 'exchange', board.parse_san('Qxd5'), .99, 2))

    def test_isolated_prepared_turn_and_reset_race(self):
        games = PracticeGames(lambda *_: self.fail('unexpected new inference'))
        sid = games.start()['session_id']
        game = games.games[sid]
        game.board = line('e4 e5 Nf3 Nc6 Bb5 a6')
        def prepare(board, *_):
            board.push_san('Bxc6')
            return prepared.Plan('b5c6', board.fen(), 'd7c6', 'recapture')
        games.prepare(sid, 0, prepare)
        with patch('profiles.isolated_board.time.sleep'):
            state = games.move(HumanMoveRequest(session_id=sid, revision=0, move='b5c6'))
        self.assertEqual(state['moves'], ['Bxc6','dxc6'])
        self.assertIsNone(game.plan)
        def slow(*args):
            games.reset(RevisionRequest(session_id=sid, revision=1))
            return object()
        games.prepare(sid, 1, slow)
        self.assertIsNone(game.plan)
