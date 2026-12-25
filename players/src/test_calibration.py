"""Profile regressions for the fixed-network practice build."""
import json
from pathlib import Path
import unittest

import chess
import numpy as np
from practice_rules import decision_delay, practice_delay, quiet_return, plan_weights, positional_choices


def config(name: str) -> dict:
    file = Path(__file__).resolve().parents[1] / 'bots' / name / 'config.json'
    return json.loads(file.read_text())


class CalibrationTests(unittest.TestCase):
    def test_mate_reply_preserves_board_and_respects_exclusions(self):
        from practice_rules import avoid_mate_in_one
        board = chess.Board()
        board.push_san("f3")
        board.push_san("e5")
        before = board.fen(), board.move_stack.copy()
        moves = [board.parse_san(m) for m in ("g4", "e4", "d4")]
        weights = np.array([.65, .35, 0.])
        np.testing.assert_array_equal(avoid_mate_in_one(board, moves, weights), [0., 1., 0.])
        self.assertEqual(before, (board.fen(), board.move_stack))
        np.testing.assert_array_equal(weights, [.65, .35, 0.])

    def test_only_escape_below_cutoff(self):
        from practice_rules import avoid_mate_in_one
        board = chess.Board("b3r1k1/p1rR2pp/2n5/2P5/8/PBB4P/2P1p1P1/3R3K b - - 1 30")
        moves = [board.parse_uci(u) for u in ("g8h8", "g8f8", "e8e6")]
        weights = avoid_mate_in_one(board, moves, np.array([.56, .44, 0.]))
        np.testing.assert_array_equal(weights, [0., 0., 1.])

    def test_continuations_use_mover_perspective_and_separate_histories(self):
        from bot import Bot, History
        from unittest.mock import Mock
        bot = Bot.__new__(Bot)
        bot.net = Mock()
        bot.net.run.return_value = [np.array([[3., 0., -3.], [-3., 0., 3.]])]
        history = History()
        moves = [history.board.parse_san(m) for m in ("e4", "d4")]
        before = history.board.fen(), history.seen.copy(), len(history.snaps)
        scores = bot.continuation_scores(history, moves)
        self.assertGreater(scores[1], scores[0])
        inputs = bot.net.run.call_args.args[1]["x"]
        self.assertFalse(np.array_equal(inputs[0], inputs[1]))
        self.assertEqual(before, (history.board.fen(), history.seen, len(history.snaps)))

    def test_answer_new_threat_before_continuing_attack(self):
        board = chess.Board()
        for san in ('e4', 'e5', 'Nf3', 'Nc6', 'Bb5', 'a6'):
            board.push_san(san)
        moves = [board.parse_san(m) for m in ('Ba4', 'a4', 'h3', 'Bxc6', 'd4')]
        original = board.fen(), board.move_stack.copy()
        q = np.full(5, .2)
        result = positional_choices(board, moves, q, np.array([True]*4 + [False]), .6)
        self.assertGreater(result[0], result[2])  # Retreat.
        self.assertGreater(result[1], result[2])  # Defend the bishop.
        np.testing.assert_array_equal(result[3:], q[3:])
        self.assertAlmostEqual(result.sum(), 1.)
        self.assertEqual(original, (board.fen(), board.move_stack))

    def test_check_evasions_keep_original_odds(self):
        board = chess.Board("4k3/b7/8/8/8/8/B6P/4K1R1 w - - 0 15")
        board.push_san("Rg2")
        board.push_san("Bf2+")
        moves = list(board.legal_moves)
        q = np.full(len(moves), 1 / len(moves))
        result = positional_choices(board, moves, q, np.ones(len(moves), dtype=bool), .6)
        np.testing.assert_array_equal(result, q)

    def test_reinforce_target_from_earlier_turn(self):
        board = chess.Board()
        for san in ('e4', 'e5', 'Nf3', 'Nc6', 'h3', 'a6'):
            board.push_san(san)
        moves = [board.parse_san(m) for m in ('d4', 'a3', 'Nxe5', 'b3')]
        q = np.array([.3, .3, .4, 0.])
        result = positional_choices(board, moves, q, np.ones(4, dtype=bool), .8)
        self.assertGreater(result[0], result[1])
        np.testing.assert_array_equal(result[2:], q[2:])

    def test_missing_bullet_clock_tracks_game_progress(self):
        from practice_rules import bullet_pressure
        weights = [bullet_pressure(ply) for ply in range(121)]
        self.assertLess(weights[20], .01)
        self.assertAlmostEqual(weights[87], .5)
        self.assertTrue(all(0 < step < .02 for step in np.diff(weights)))
        self.assertEqual(bullet_pressure(220), bullet_pressure(120))

    def test_real_clock_has_no_scramble_cliff(self):
        from practice_rules import bullet_pressure
        weights = [bullet_pressure(90, seconds/60) for seconds in range(60, -1, -1)]
        self.assertEqual(weights[30], 0.)
        self.assertEqual(weights[57], 1.)
        self.assertTrue(all(0 <= step < .06 for step in np.diff(weights)))
        self.assertEqual(bullet_pressure(10, .25), bullet_pressure(100, .25))

    def test_passer_plan_survives_intervening_moves_and_color_flip(self):
        board = chess.Board("6k1/7p/8/3P4/8/8/P6P/R5K1 w - - 0 30")
        for san in ('h3', 'h6', 'Kh2', 'Kh7'):
            board.push_san(san)
        for b in (board, board.mirror()):
            moves = [chess.Move.from_uci(m) for m in (
                ('a1d1', 'd5d6', 'a2a3') if b.turn else ('a8d8', 'd4d3', 'a7a6'))]
            self.assertTrue(all(b.is_legal(m) for m in moves))
            snapshot = b.fen(), list(b.move_stack)
            q = np.array([.25, .25, .5])
            result = plan_weights(b, moves, q, np.ones(3, dtype=bool), 1.5)
            np.testing.assert_allclose(result, [.3, .3, .4])
            self.assertEqual(snapshot, (b.fen(), b.move_stack))
            np.testing.assert_allclose(q, [.25, .25, .5])

    def test_blocked_passer_and_tactical_exclusions(self):
        b = chess.Board("6k1/2p4p/8/3P4/8/8/P6P/R5K1 w - - 0 30")
        moves = [b.parse_san(m) for m in ('Rd1', 'd6', 'a3')]
        q = np.array([.25, .25, .5])
        np.testing.assert_allclose(plan_weights(b, moves, q, np.ones(3, dtype=bool), 1.5), q)
        b.remove_piece_at(chess.C7)
        np.testing.assert_allclose(plan_weights(b, moves, q, np.array([False, False, True]), 1.5), q)
        b.set_piece_at(chess.B3, chess.Piece(chess.KNIGHT, chess.BLACK))
        result = plan_weights(b, moves, q, np.ones(3, dtype=bool), 1.5)
        self.assertEqual(result[0], q[0])
        self.assertGreater(result[1], q[1])

    def test_reinforce_existing_pressure(self):
        b = chess.Board("6k1/3p4/8/8/8/8/7P/1B1R2K1 w - - 0 30")
        moves = [b.parse_san(m) for m in ('Bf5', 'h3', 'Rxd7')]
        q = np.array([.25, .25, .5])
        result = plan_weights(b, moves, q, np.ones(3, dtype=bool), 1.5)
        self.assertGreater(result[0], result[1])
        self.assertEqual(result[2], q[2])

    def test_practice_keeps_alternative_and_skips_quiet_undo(self):
        from unittest.mock import Mock
        from bot import Bot, History
        import threading
        for name in ('tal', 'caruana'):
            bot = Bot.__new__(Bot)
            bot.lock = threading.Lock()
            bot.player = name
            bot.cfg = config(name)
            bot.time = None
            bot.rng = Mock()
            bot.rng.choices.return_value = [1]
            h = History()
            h.push(chess.Move.from_uci('g1f3'))
            h.push(chess.Move.from_uci('d7d5'))
            moves = [h.board.parse_san(m) for m in ('Ng1', 'd4', 'c4')]
            bot.policy = lambda _: (moves, np.array([.55, .43, .02]), 0)
            bot.choose(h, practice=True)
            weights = bot.rng.choices.call_args.args[1]
            np.testing.assert_allclose(weights, [0., .43/.45, .02/.45])
            self.assertEqual(len(h.board.move_stack), 2)

    def test_bullet_review_preserves_close_odds_and_avoids_large_losses(self):
        from bot import Bot, History
        from unittest.mock import Mock
        bot = Bot.__new__(Bot)
        h = History()
        for san in ("e4", "e5", "Nf3", "Nc6", "Bb5", "a6"):
            h.push(h.board.parse_san(san))
        moves = [h.board.parse_san(m) for m in ("Ba4", "Bxc6", "O-O", "d3")]
        p = np.array([.35, .25, .4, 0.])
        bot.continuation_scores = Mock(return_value=np.array([.18, .52, .51]))
        result = bot.review(h, moves, p, .75)
        self.assertAlmostEqual(result[0] / result[1], .35 / .25)
        self.assertLess(result[2], .01)
        self.assertEqual(result[3], 0.)
        self.assertAlmostEqual(result.sum(), 1.)
        np.testing.assert_array_equal(bot.review(h, moves, p, .03), p)
        self.assertEqual(bot.continuation_scores.call_count, 1)

    def test_bullet_can_find_low_probability_defense(self):
        from bot import Bot, History
        from unittest.mock import Mock
        bot = Bot.__new__(Bot)
        h = History()
        for san in ("e4", "e5", "Nf3", "Nc6", "Bb5", "a6"):
            h.push(h.board.parse_san(san))
        moves = [h.board.parse_san(m) for m in ("O-O", "Ba4")]
        bot.continuation_scores = Mock(return_value=np.array([.22, .52]))
        result = bot.review(h, moves, np.array([.995, .005]), 1.)
        self.assertGreater(result[1], .95)

    def test_bullet_proposals_use_only_scratch_network(self):
        from bot import Bot, History
        from unittest.mock import patch
        bot = Bot("caruana", threads=1, seed=7)
        self.addCleanup(bot.close)
        h = History()
        with patch.object(bot, "policy", side_effect=AssertionError("legacy policy used")):
            for ply in range(60):
                if h.board.is_game_over():
                    break
                fen = h.board.fen()
                move, info = bot.choose(h, practice=True, base=60, clock=60-ply)
                self.assertEqual(h.board.fen(), fen)
                self.assertIn(move, h.board.legal_moves)
                self.assertEqual(info["known"], 0)
                h.push(move)
        self.assertFalse(bot.opening_draws)
        with patch.object(bot.bullet_net, "policy", side_effect=AssertionError("bullet in rapid")):
            bot.choose(History(), practice=True, base=60, control="rapid")

    def test_whole_board_exposure(self):
        from bullet_net import exposure, describe
        board = chess.Board("4k3/8/8/8/8/2n5/7P/3Q2K1 w - - 0 25")
        self.assertEqual(exposure(board, chess.WHITE), (9, 1))
        moves, features = describe(board, .75)
        self.assertEqual(features.shape, (len(moves), 159))
        self.assertEqual(board.fen(), "4k3/8/8/8/8/2n5/7P/3Q2K1 w - - 0 25")
        board.push_san("Qd2")
        self.assertEqual(exposure(board, chess.WHITE), (0, 0))

    def test_bullet_pawn_structure(self):
        from bullet_net import structure, pawn_shape
        board = chess.Board("4k3/8/8/3P4/8/3P4/8/4K3 w - - 0 25")
        self.assertEqual(structure(board), structure(board.mirror()))
        self.assertEqual(pawn_shape(board, chess.WHITE), (2, 2, 1))
        board.push_san("d6")
        self.assertGreater(pawn_shape(board, chess.WHITE)[2], 1)

    def test_bullet_endgame_keeps_non_stalemating_choices(self):
        from bullet_net import finish_ending
        board = chess.Board("7k/8/6Q1/7K/8/3P2P1/7P/8 w - - 9 61")
        moves = [board.parse_san(m) for m in ("h4", "Qe8+", "Qh6+")]
        p = np.array([.5, .2, .3])
        # Qh6 allows one fewer escape than Qe8.
        result = finish_ending(board, moves, p)
        self.assertEqual(result[0], 0.)
        self.assertGreater(result[2], result[1])
        self.assertAlmostEqual(result.sum(), 1.)
        self.assertFalse(board.move_stack)
        np.testing.assert_array_equal(finish_ending(board, moves[:1], p[:1]), p[:1])

    def test_bullet_lone_king_mate(self):
        from bullet_net import finish_ending
        board = chess.Board("7k/8/5KQ1/8/8/8/8/8 w - - 0 42")
        moves = [board.parse_san(m) for m in ("Qg7#", "Qe8+")]
        np.testing.assert_array_equal(finish_ending(board, moves, np.array([.1, .9])), [1., 0.])

    def test_bullet_looks_beyond_likely_moves_to_escape_mate(self):
        from bullet_net import tactical_choices
        b = chess.Board()
        for san in ("f3", "e5"):
            b.push_san(san)
        moves = [b.parse_san(m) for m in ("g4", "e4")]
        weights = tactical_choices(b, moves, np.array([.995, .005]), .1)
        np.testing.assert_array_equal(weights, [0., 1.])
        self.assertEqual(len(b.move_stack), 2)
        b.push_san("g4")
        moves = [b.parse_san(m) for m in ("Nc6", "Qh4#")]
        weights = tactical_choices(b, moves, np.array([.995, .005]), .1)
        np.testing.assert_array_equal(weights, [0., 1.])

    def test_bullet_saves_attacked_queen(self):
        from bullet_net import tactical_choices, tactical_balance
        b = chess.Board("4k3/8/8/8/8/2n5/7P/3Q2K1 w - - 0 25")
        moves = [b.parse_san(m) for m in ("h3", "Qd2")]
        self.assertEqual(tactical_balance(b, moves[0]), -9)
        self.assertLess(tactical_choices(b, moves, np.array([.65, .35]), 1.)[0], .01)
        self.assertFalse(b.move_stack)

    def test_bullet_preserves_safe_choices_and_counts_recaptures(self):
        from bullet_net import tactical_choices, tactical_balance
        b = chess.Board()
        moves = [b.parse_san(m) for m in ("e4", "d4", "Nf3")]
        p = np.array([.45, .35, .2])
        np.testing.assert_allclose(tactical_choices(b, moves, p, 1.), p)
        for san in ("e4", "d5"):
            b.push_san(san)
        self.assertEqual(tactical_balance(b, b.parse_san("exd5")), 0)

    def test_bullet_fork_needs_a_safe_landing(self):
        from bullet_net import fork_risk
        b = chess.Board("4k3/8/8/8/1n6/8/8/R3K3 b - - 0 25")
        self.assertEqual(fork_risk(b), 5)  # Nc2+ also attacks Ra1.
        self.assertFalse(b.move_stack)
        b.set_piece_at(chess.D1, chess.Piece(chess.QUEEN, chess.WHITE))
        self.assertEqual(fork_risk(b), 0)  # Qxc2

    def test_bullet_passed_pawn_progress(self):
        from bullet_net import purpose
        b = chess.Board("7k/8/3P4/8/8/8/1P6/K7 w - - 0 45")
        self.assertGreater(purpose(b, b.parse_san("d7"), 0), 0)
        self.assertFalse(b.move_stack)

    def test_bullet_familiar_opening_is_still_sampled(self):
        from bullet_net import BulletNet
        net = BulletNet(Path(__file__).resolve().parents[1] / 'bullet/caruana/net.onnx')
        board = chess.Board()
        board.push_san("e4")
        board.push_san("e5")
        moves, p = net.policy(board, 1.)
        self.assertGreater(p[moves.index(board.parse_san("Nc3"))], .5)
        self.assertGreater(p[moves.index(board.parse_san("Nf3"))], .05)
        self.assertAlmostEqual(p.sum(), 1.)

    def test_bullet_can_answer_a_capture_on_another_square(self):
        from bullet_net import tactical_balance
        board = chess.Board("q5k1/8/8/8/1n6/8/2R3BP/6K1 w - - 0 25")
        # After h3, Nxc2 would drop the queen to Bxa8.
        original = board.fen()
        self.assertEqual(tactical_balance(board, board.parse_san("h3")), 0)
        self.assertEqual(board.fen(), original)
        self.assertFalse(board.move_stack)

    def test_bullet_reconsiders_overlooked_queen(self):
        from bullet_net import tactical_choices
        board = chess.Board("6k1/8/3q4/8/5B2/6P1/7P/6K1 w - - 0 25")
        moves = [board.parse_san(m) for m in ("h3", "Bxd6")]
        weights = tactical_choices(board, moves, np.array([.995, .005]), 1.)
        self.assertGreater(weights[1], weights[0])
        self.assertAlmostEqual(weights.sum(), 1.)

    def test_bullet_special_moves(self):
        from bullet_net import BulletNet
        net = BulletNet(Path(__file__).resolve().parents[1] / 'bullet/caruana/net.onnx')
        for fen in ("4k3/P7/8/8/8/8/8/4K3 w - - 0 42",
                    "r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 20",
                    "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 30"):
            board = chess.Board(fen)
            moves, probs = net.policy(board, .3)
            self.assertEqual(set(moves), set(board.legal_moves))
            self.assertAlmostEqual(probs.sum(), 1)
            self.assertEqual(board.fen(), fen)

    def test_board_tempo(self):
        def delay(seconds, base=600, clock=500, uncertainty=1., forced=False):
            return practice_delay(seconds, base, clock, uncertainty, forced, False)
        self.assertLess(delay(148), 20)
        self.assertLess(delay(8, forced=True), .56)
        self.assertLess(delay(8, uncertainty=0.), delay(8))
        self.assertTrue(0 < delay(.4, 60, 55) < delay(2, 60, 55))
        self.assertEqual(delay(1, 60, 3), 0)

    def test_quiet_return_spares_attacked_knight(self):
        board = chess.Board()
        board.push_san('Nf3')
        board.push_san('d5')
        self.assertTrue(quiet_return(board, board.parse_san('Ng1')))
        self.assertFalse(quiet_return(board, board.parse_san('Ne5')))
        board.pop()
        board.push_san('e5')
        board.push_san('Nxe5')
        board.push_san('d6')
        self.assertFalse(quiet_return(board, board.parse_san('Nf3')))

    def test_network_only_startup_and_play(self):
        from unittest.mock import patch
        from bot import Bot, History
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected worker")):
            for name in ("tal", "caruana"):
                player = Bot(name, threads=1, seed=4)
                self.addCleanup(player.close)
                history = History()
                for san in ("e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Ba4", "Nf6", "O-O", "Be7"):
                    history.push(history.board.parse_san(san))
                for _ in range(20):
                    if history.board.is_game_over():
                        break
                    move, info = player.choose(history, practice=True, base=60, clock=12)
                    self.assertTrue(history.board.is_legal(move))
                    self.assertIsNone(info["wp"])
                    self.assertFalse(info.get("resign", False))
                    history.push(move)

    def test_rapid_familiarity_and_exemptions(self):
        cfg = config('tal')
        def delay(phase='opening', known=True, rec=False, forced=False):
            return decision_delay(4., 600, 580, phase, known, rec, forced, 1., cfg)
        self.assertLess(delay(), delay(known=False))
        self.assertLess(delay(known=False), 4.)
        self.assertEqual(delay('middle'), 4.)
        self.assertEqual(delay(forced=True), 4.)
        self.assertEqual(delay(rec=True), 4.)

    def test_bullet_clock_and_upper_tail(self):
        cfg = config('caruana')
        def delay(t, clock=40):
            return decision_delay(t, 60., clock, 'middle', False, False, False, 1., cfg)
        values = [delay(i/100) for i in range(270, 350)]
        self.assertTrue(all(x < y for x, y in zip(values, values[1:])))
        self.assertLess(delay(3., 12), delay(3.))
        for clock in (0., .1, 1., 5., 10.):
            self.assertLessEqual(delay(8., clock), .35*clock)

if __name__ == '__main__':
    unittest.main()
