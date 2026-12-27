import os
import random
import unittest
from unittest.mock import Mock, patch

import chess
import numpy as np

from bot import Bot, History
from bullet_search import (adjust_exchanges, blend_preferences, child, decision_pressure,
                           endgame_weight, evaluate, plan_replies, player_weights,
                           prepared_choice, review, sample_weights)
from encoding import legal_indices


def line(*moves):
    h = History()
    for san in moves:
        h.push(h.board.parse_san(san))
    return h


class SearchTests(unittest.TestCase):
    def test_castling_instead_of_automatic_recapture(self):
        # Caruana played 9.O-O-O after 8...cxd4 with 55.8 seconds left.
        h = line("e4", "e6", "Nc3", "d5", "Nf3", "dxe4", "Nxe4", "Nd7",
                 "d4", "Ngf6", "Bd3", "c5", "Qe2", "Be7", "Bg5", "cxd4")
        moves = [h.board.parse_san(m) for m in ("Nxd4", "O-O-O", "Nxf6+", "O-O", "Bxf6")]
        instinct = np.array([.9701, .0265, .001, .0024, 0.])
        raw = np.array([.7215, .1425, .0575, .0159, .005])
        bot = Mock()
        bot.policy.return_value = moves, np.array([.2647, .5911, .0623, .0436, .0095]), 0
        scores = dict(zip(moves, [.4545, .4942, .4662, .4962, .4832]))

        def evaluate_moves(bot, history, candidates, deep):
            return np.array([scores[m] for m in candidates])

        with patch("bullet_search.evaluate", evaluate_moves):
            with patch("bullet_search.blend_preferences", wraps=blend_preferences) as blend:
                review(bot, h, moves, instinct, 10, False, raw)
                review(bot, h, moves, instinct, 55.8, False, raw, preparing=True)
                blend.assert_not_called()
                weights = review(bot, h, moves, instinct, 55.8, False, raw)
                blend.assert_called_once()
        self.assertGreater(weights[1], weights[0])
        self.assertGreater(weights[0], 0.)
        self.assertAlmostEqual(weights.sum(), 1.)

    def test_pawn_grab_allows_quiet_rook_trap(self):
        from bullet_search import follow_through, rook_traps_queen
        board = chess.Board("5k2/5p1p/pq4r1/1p3p2/3pbP1Q/7P/PPP2RP1/4R1K1 w - - 3 26")
        moves = [board.parse_san(m) for m in ("Qxh7", "Kh2")]
        weights = np.array([.65, .35])
        scores = np.array([.48, .46])
        fen = board.fen()
        self.assertTrue(rook_traps_queen(board, moves[0]))  # ...Rh6
        revised = follow_through(board, moves, weights, scores, weights, False)
        self.assertLess(revised[0], .1)
        self.assertEqual(board.fen(), fen)
        # Without the bishop covering g6 the queen can escape.
        board.remove_piece_at(chess.E4)
        self.assertFalse(rook_traps_queen(board, moves[0]))
        np.testing.assert_array_equal(follow_through(board, moves, weights, scores, weights, False), weights)

    def test_blend_keeps_exclusions_and_limits_weak_alternatives(self):
        weights = np.array([.48, .42, .1, 0.])
        scores = np.array([.54, .52, .43, .22])
        policy = np.array([.20, .15, .30, .35])
        result = blend_preferences(weights, scores, policy, policy)
        self.assertAlmostEqual(result.sum(), 1.)
        self.assertEqual(result[3], 0.)
        self.assertLessEqual(result[2], weights[2])
        self.assertTrue(np.all(result[:3] > 0.))

    def test_position_policy_alone_cannot_switch_to_worse_plan(self):
        weights = np.array([.52, .48])
        scores = np.array([.54, .52])
        result = blend_preferences(weights, scores, np.array([.25, .75]), np.array([.7, .3]))
        np.testing.assert_array_equal(result, weights)

    def test_context_only_redistributes_close_alternatives(self):
        from bullet_search import prefer_context
        weights = np.array([.4, .4, .2, 0.])
        scores = np.array([.5, .47, .39, .5])
        raw = np.array([.02, .28, .4, .3])
        revised = prefer_context(weights, scores, raw, 0.)
        self.assertAlmostEqual(revised.sum(), 1.)
        self.assertGreater(revised[1], revised[0])
        np.testing.assert_array_equal(revised[2:], weights[2:])
        np.testing.assert_array_equal(prefer_context(weights, scores, raw, 1.), weights)
        np.testing.assert_array_equal(prefer_context(weights, np.array([.5, .4, .39, .5]), raw, 0.), weights)

    def test_context_policy_does_not_replace_tactical_proposals(self):
        from bullet_net import BulletNet, FEATURES, TACTICAL_FEATURES
        net = BulletNet.__new__(BulletNet)
        net.continuations = {}
        board = chess.Board()
        logits = np.arange(board.legal_moves.count(), dtype=float)[:, None]
        net.tactical, net.net = Mock(), Mock()
        net.tactical.run.return_value = [logits]
        net.net.run.return_value = [-logits]
        _, prior = net.policy(board, .8)
        _, _, preview = net.policy(board, .8, include_raw=True, preparing=True)
        np.testing.assert_array_equal(prior, preview)
        net.net.run.assert_not_called()
        _, proposals, style = net.policy(board, .8, include_raw=True)
        self.assertEqual(net.tactical.run.call_args.args[1]['features'].shape[1], TACTICAL_FEATURES)
        self.assertEqual(net.net.run.call_args.args[1]['features'].shape[1], FEATURES)
        np.testing.assert_array_equal(prior, proposals)
        self.assertEqual(style.argmax(), 0)
        self.assertEqual(proposals.argmax(), len(logits) - 1)
        self.assertAlmostEqual(style.sum(), 1.)

    def test_discovered_attack_depends_on_actual_history(self):
        from bullet_net import describe
        board = chess.Board("3r2k1/8/3n4/8/8/3Q4/P7/6K1 w - - 0 25")
        board.push_san("a3")
        board.push_san("Nf5")
        before = board.fen(), board.move_stack.copy()
        moves, x = describe(board, .5)
        queen = x[moves.index(board.parse_san("Qc3"))]
        self.assertEqual(queen[162], 0)  # knight does not attack d3
        self.assertEqual(queen[239], 1)  # rook now attacks d3
        self.assertEqual(queen[208], 1)  # opponent moved a knight
        self.assertEqual(queen[223], 1)  # own previous move was a pawn
        _, no_history = describe(board.copy(stack=False), .5)
        self.assertFalse(no_history[:, 207:247].any())
        self.assertEqual(before, (board.fen(), board.move_stack))

    def test_turn_context_distinguishes_capture_and_check(self):
        from bullet_net import describe
        board = line("e4", "e5", "Nf3", "Nc6", "Bc4", "Nf6", "Bxf7+").board
        _, features = describe(board, .75)
        self.assertTrue(features[:, 209].all())  # bishop
        self.assertTrue(features[:, 214].all())  # captured pawn
        self.assertTrue(features[:, 219].all())  # gave check
        ep = line("e4", "a6", "e5", "d5", "exd6").board
        _, features = describe(ep, .8)
        self.assertTrue(features[:, 214].all())

    def test_fast_review_preserves_a_safe_follow_up(self):
        from bullet_search import include_follow_up
        b = line("e4", "e5", "Nf3", "Nc6", "Bb5", "a6").board
        moves = [b.parse_san(s) for s in ("O-O", "d3", "Ba4")]
        prior = np.array([.56, .28, .16])
        selected = [0, 1]
        include_follow_up(b, moves, selected, prior, prior)
        self.assertEqual(selected, [0, 1, 2])
        for board, instinct in [(b.copy(stack=False), prior), (b, np.array([.6, .39, .01]))]:
            selected = [0, 1]
            include_follow_up(board, moves, selected, prior, instinct)
            self.assertEqual(selected, [0, 1])

    def test_short_clock_keeps_knight_plan_without_changing_normal_review(self):
        # Recorded continuation 59.Ne4 Be3 60.Nc5 with 4.5 seconds left.
        h = History(chess.Board("8/4k3/2KN1p2/5P2/1p6/1P6/3b4/8 w - - 11 59"))
        for san in ("Ne4", "Be3"):
            h.push(h.board.parse_san(san))
        moves = [h.board.parse_san(san) for san in ("Kb5", "Kd5", "Nc5", "Kb7")]
        instinct = np.array([.39, .2, .2, .21])
        bot = Mock()
        bot.policy.return_value = moves, np.array([.4, .31, .22, .07]), 0
        with patch("bullet_search.evaluate", side_effect=lambda bot, h, ms, deep: np.full(len(ms), .5)):
            fast = review(bot, h, moves, instinct, 4.5, False)
            preview = review(bot, h, moves, instinct, 4.5, False, preparing=True)
            normal = review(bot, h, moves, instinct, 30, False)
        self.assertEqual(preview[2], 0.)
        self.assertGreater(fast[2], 0.)
        self.assertEqual(fast[3], 0.)
        self.assertAlmostEqual(fast.sum(), 1.)
        self.assertGreater(normal[3], 0.)

    def test_follow_up_rejects_an_unforced_return(self):
        from bullet_search import include_follow_up
        b = line("e4", "e5", "Nf3", "Nc6").board
        moves = [b.parse_san(s) for s in ("Bc4", "Bb5", "Ng1")]
        prior = np.array([.56, .28, .16])
        selected = [0, 1]
        include_follow_up(b, moves, selected, prior, prior)
        self.assertEqual(selected, [0, 1])

    def test_move_context_recognizes_attack_and_cover(self):
        from bullet_net import describe
        h = line("e4", "d5", "exd5", "Qxd5", "Nc3")
        b = h.board
        before = b.fen(), b.move_stack.copy()
        moves, features = describe(b, .9)
        queen = features[moves.index(b.parse_san("Qa5"))]
        pawn = features[moves.index(b.parse_san("e6"))]
        self.assertEqual(queen[162], 1)  # knight attacks queen on d5
        self.assertEqual(pawn[162], 0)
        self.assertEqual(pawn[172], 1)  # e6 covers d5
        _, no_history = describe(b.copy(stack=False), .9)
        self.assertEqual(no_history[:, 162].sum(), 0)
        self.assertEqual(before, (b.fen(), b.move_stack))

    def test_recapture_context_and_history_window(self):
        from bullet_net import describe
        board = line("e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Bxc6").board
        moves, features = describe(board, .45)
        for san in ("dxc6", "bxc6"):
            self.assertEqual(features[moves.index(board.parse_san(san)), 160], 1)
        self.assertEqual(features[moves.index(board.parse_san("a5")), 160], 0)
        _, recent = describe(board.copy(stack=6), .45)
        np.testing.assert_array_equal(features, recent)

    def test_context_is_color_symmetric_and_handles_terminal_board(self):
        from bullet_net import describe, FEATURES
        white = chess.Board()
        black = white.mirror()
        for san in ("e4", "d5", "exd5", "Qxd5", "Nc3"):
            move = white.parse_san(san)
            white.push(move)
            black.push(chess.Move(move.from_square ^ 56, move.to_square ^ 56))
        ms, x = describe(white, .7)
        other, y = describe(black, .7)
        for i, move in enumerate(ms):
            j = other.index(chess.Move(move.from_square ^ 56, move.to_square ^ 56))
            np.testing.assert_array_equal(x[i, 159:], y[j, 159:])
        _, empty = describe(line("f3", "e5", "g4", "Qh4#").board, .9)
        self.assertEqual(empty.shape, (0, FEATURES))

    def test_recover_defense_absent_from_scratch_shortlist(self):
        h = line("e4", "e5", "Nf3", "Nc6", "Bb5", "a6")
        moves = [h.board.parse_san(m) for m in ("O-O", "Ba4")]
        bot = Mock()
        bot.policy.return_value = (moves[::-1], np.array([.3, .7]), 0)
        with patch("bullet_search.evaluate", return_value=np.array([.15, .55])):
            weights = review(bot, h, moves, np.array([1., 0.]), 50, False)
        np.testing.assert_array_equal(weights, [0., 1.])

    def test_never_reintroduce_mating_reply(self):
        h = line("f3", "e5")
        moves = [h.board.parse_san(m) for m in ("g4", "e4")]
        bot = Mock()
        bot.policy.return_value = (moves, np.array([.999, .001]), 0)
        weights = review(bot, h, moves, np.array([0., 1.]), 2, False)
        np.testing.assert_array_equal(weights, [0., 1.])

    def test_reply_refutes_favorite_without_changing_history(self):
        h = line("e4", "c5")
        moves = [h.board.parse_san(m) for m in ("Nf3", "Nc3")]
        before = h.board.fen(), h.seen.copy(), h.snaps.copy(), h.board.move_stack.copy()
        bot = Mock(cfg={"king_takes_rook": True})
        with patch("bullet_search.predict", side_effect=[
            (np.array([.40, .42]), np.zeros((2, 4288))),
            (np.array([.10, .58]), None)
        ]) as net:
            scores = evaluate(bot, h, moves, deep=True)
        self.assertLess(scores[0], scores[1])
        self.assertEqual(net.call_count, 2)
        self.assertEqual(before, (h.board.fen(), h.seen, h.snaps, h.board.move_stack))

    def test_forcing_reply_behind_quiet_favorite(self):
        h = line("e4", "d5")
        move = h.board.parse_san("Nc3")
        branch = child(h, move)
        replies, indices = legal_indices(branch.board, True)
        logits = np.full((1, 4288), -20.)
        for san, score in (("Nf6", 2.), ("dxe4", 1.)):
            reply = branch.board.parse_san(san)
            logits[0, indices[replies.index(reply)]] = score
        bot = Mock(cfg={"king_takes_rook": True})
        with patch("bullet_search.predict", side_effect=[
            (np.array([.3]), logits), (np.array([.9, .1]), None)
        ]) as net:
            scores = evaluate(bot, h, [move], deep=True)
        self.assertEqual(len(net.call_args.args[1]), 2)
        self.assertLess(scores[0], .3)

    def test_capture_bias_preserves_tactics_and_recaptures(self):
        h = line("e4", "d5", "exd5", "Qxd5", "d4", "Qxd4")
        b = h.board
        moves = [b.parse_san(san) for san in ("Qxd4", "Qf3", "Nc3")]
        w = np.array([.4, .4, .2])
        result = adjust_exchanges(b, moves, w, np.array([.53, .58, .38]), w)
        self.assertGreater(result[0], result[1])
        np.testing.assert_array_equal(adjust_exchanges(b, moves, w, np.array([.7, .5, .4]), w), w)

    def test_unnecessary_capture_loses_weight_without_reviving_a_refuted_move(self):
        b = line("e4", "d5").board
        moves = [b.parse_san(san) for san in ("exd5", "Nc3", "a3")]
        w = np.array([.4, .6, 0.])
        result = adjust_exchanges(b, moves, w, np.array([.50, .58, .3]), w)
        self.assertLess(result[0], w[0])
        self.assertEqual(result[2], 0.)
        self.assertAlmostEqual(result.sum(), 1.)

    def test_last_pawn_capture_requires_a_safe_win(self):
        from bullet_search import last_pawn
        for fen, san, wins in (
            ("8/8/8/6Rp/8/7k/5K2/8 w - - 0 90", "Rxh5", True),
            ("8/8/8/6Rp/7k/8/5K2/8 w - - 0 90", "Rxh5+", False),
            ("k7/2K5/1p6/8/8/8/8/1Q6 w - - 0 90", "Qxb6", False),
        ):
            h = History(chess.Board(fen))
            moves = [h.board.parse_san(san)]
            result = last_pawn(h, moves, np.zeros(1))
            if wins:
                np.testing.assert_array_equal(result, [1.])
            else:
                self.assertIsNone(result)
            self.assertFalse(h.board.move_stack)

    def test_rook_avoids_checking_loop_when_it_can_approach(self):
        from bullet_search import avoid_rook_loop
        h = History(chess.Board("8/8/8/7p/8/6Rk/5K2/8 b - - 5 93"))
        for san in ("Kh4", "Rg2", "Kh3", "Rg5", "Kh4", "Rg1", "Kh3"):
            h.push(h.board.parse_san(san))
        moves = [h.board.parse_san(san) for san in ("Rg3+", "Kf3")]
        before = h.board.fen(), h.seen.copy()
        result = avoid_rook_loop(h, moves, np.array([.7, .3]))
        np.testing.assert_array_equal(result, [0., 1.])
        self.assertEqual(before, (h.board.fen(), h.seen))

    def test_ladder_mate_over_waiting(self):
        from bullet_net import finish_ending
        board = chess.Board("4k3/8/8/8/8/8/R6R/4K3 w - - 0 1")
        moves = [board.parse_san(m) for m in ("Ra7", "Kd1")]
        weights = finish_ending(board, moves, np.array([.01, .99]))
        np.testing.assert_array_equal(weights, [1., 0.])
        self.assertFalse(board.move_stack)

    def test_fast_choices_leave_inferior_moves_and_exclusions_alone(self):
        from bullet_search import bullet_priorities
        board = chess.Board()
        moves = [board.parse_san(m) for m in ("e4", "d4", "c4", "a4")]
        weights = np.array([.6, .3, .1, 0.])
        scores = np.array([.5, .49, .41, .5])
        raw = np.array([.1, .4, .2, .3])
        fast = bullet_priorities(board, moves, weights, scores, 5, 1., raw)
        self.assertGreater(fast[1], weights[1])
        np.testing.assert_array_equal(fast[2:], weights[2:])
        self.assertAlmostEqual(fast.sum(), 1.)
        np.testing.assert_allclose(bullet_priorities(board, moves, weights, scores, 35, 1., raw), weights)

    def test_safe_exchange_preferred_only_in_clear_win(self):
        from bullet_search import bullet_priorities
        board = chess.Board("4k3/8/8/8/8/r7/8/R3K2Q w - - 0 30")
        moves = [board.parse_san(m) for m in ("Rxa3", "Rd1")]
        w = np.array([.5, .5])
        self.assertGreater(bullet_priorities(board, moves, w, w + .45, 8, .5, None)[0], .5)
        np.testing.assert_allclose(bullet_priorities(board, moves, w, w, 8, .5, None), w)

    def test_rook_with_pawns_avoids_repeating_against_a_bare_king(self):
        from bullet_net import finish_ending
        board = chess.Board("8/8/6p1/5p2/1K6/3k4/2r5/8 w - - 11 73")
        for san in ("Kb3", "Kd2", "Kb4"):
            board.push_san(san)
        moves = [board.parse_san(m) for m in ("Kd3", "f4")]
        weights = finish_ending(board, moves, np.array([.95, .05]))
        np.testing.assert_array_equal(weights, [0., 1.])
        self.assertEqual(len(board.move_stack), 3)

    def test_rook_and_queen_finish_against_center_seeking_king(self):
        from bullet_net import finish_ending
        for fen in ("8/1k6/8/8/6R1/7K/8/8 w - - 0 52", "4k3/8/8/7K/6Q1/8/8/8 w - - 0 52"):
            board = chess.Board(fen)
            for _ in range(60):
                if board.is_game_over(claim_draw=True):
                    break
                moves = list(board.legal_moves)
                if board.turn:
                    before = board.fen(), board.move_stack.copy()
                    weights = finish_ending(board, moves, np.ones(len(moves)) / len(moves))
                    self.assertEqual(before, (board.fen(), board.move_stack))
                    move = moves[weights.argmax()]
                else:
                    def escape(m):
                        rank, file = divmod(m.to_square, 8)
                        return (board.is_capture(m), min(file, rank, 7-file, 7-rank),
                                chess.square_distance(m.to_square, board.king(chess.WHITE)))
                    move = max(moves, key=escape)
                board.push(move)
            self.assertTrue(board.is_checkmate(), board.fen())

    def test_terminal_positions_override_neural_values(self):
        h = History(chess.Board("7k/8/5KQ1/8/8/8/8/8 w - - 0 42"))
        moves = [h.board.parse_san(m) for m in ("Qg7#", "Qf7")]
        with patch("bullet_search.predict", return_value=(np.array([.99, .01]), None)):
            np.testing.assert_array_equal(evaluate(Mock(), h, moves, True), [1., .5])

    def test_complexity_and_time_change_close_decisions(self):
        board = line("e4", "e5", "Nf3", "Nc6").board
        clear = np.array([.92, .05, .03])
        split = np.array([.36, .34, .30])
        easy = decision_pressure(board, clear, clear, 50)
        tense = decision_pressure(board, split, clear, 50)
        rushed = decision_pressure(board, split, clear, 7)
        self.assertLess(easy, tense)
        self.assertLess(tense, rushed)
        scores = np.array([.55, .48, .25])
        distributions = [sample_weights(split, scores, p) for p in (easy, tense, rushed)]
        self.assertLess(distributions[0][1], distributions[1][1])
        self.assertLess(distributions[1][1], distributions[2][1])
        for weights in distributions:
            self.assertEqual(weights[2], 0.)
            self.assertAlmostEqual(weights.sum(), 1.)

    def test_recent_check_adds_pressure_without_mutating_history(self):
        board = line("e4", "d5", "exd5", "Qxd5", "Nc3", "Qe5+", "Be2", "Nf6").board
        before = board.fen(), board.move_stack.copy()
        p = np.array([.55, .45])
        self.assertGreater(decision_pressure(board, p, p, 40),
                           decision_pressure(board.copy(stack=False), p, p, 40))
        self.assertEqual(before, (board.fen(), board.move_stack))

    def test_player_preference_survives_small_value_disagreement(self):
        prior = np.array([.50, .45, .05])
        scores = np.array([.56, .50, .27])
        strategic = np.array([.15, .81, .04])
        weights = player_weights(prior, scores, .5, .65, strategic, 0.)
        self.assertGreater(weights[1], weights[0])
        self.assertEqual(weights[2], 0.)
        self.assertAlmostEqual(weights.sum(), 1.)

    def test_pressure_can_restore_playable_choice_but_not_forced_loss(self):
        prior = np.array([.6, .35, .05])
        scores = np.array([.63, .46, .21])
        steady = player_weights(prior, scores, 0., 0., prior, 0.)
        rushed = player_weights(prior, scores, 1., 0., prior, 0.)
        np.testing.assert_array_equal(steady, [1., 0., 0.])
        self.assertGreater(rushed[1], 0.)
        self.assertEqual(rushed[2], 0.)
        self.assertGreater(rushed[0], rushed[1])
        ending = player_weights(prior, scores, 1., 0., prior, 1.)
        np.testing.assert_array_equal(ending, [1., 0., 0.])

    def test_late_move_number_does_not_force_endgame_play(self):
        board = chess.Board()
        board.fullmove_number = 55
        self.assertEqual(endgame_weight(board), 0.)
        board = chess.Board("8/5k2/4p3/8/8/4P3/5K2/8 w - - 0 20")
        self.assertEqual(endgame_weight(board), 1.)

    def test_rushed_ending_keeps_playable_alternatives(self):
        prior = np.array([.5, .4, .1])
        scores = np.array([.63, .57, .25])
        calm = player_weights(prior, scores, 0., 0., prior, 1.)
        rushed = player_weights(prior, scores, 1., 0., prior, 1.)
        self.assertGreater(rushed[1], calm[1])
        self.assertEqual(rushed[2], 0.)
        self.assertGreater(rushed[0], rushed[1])

    def test_only_defense_survives_maximum_pressure(self):
        scores = np.array([.14, .52, .23])
        weights = sample_weights(np.array([.99, .001, .009]), scores, pressure=1.)
        np.testing.assert_array_equal(weights, [0., 1., 0.])

    def test_alternatives_preserve_close_moves_and_protect_only_defense(self):
        from bullet_search import review_alternatives
        w = np.array([.6, .3, .1])
        np.testing.assert_array_equal(review_alternatives(w, np.array([.6, .57, .48]), False), w)
        scores = np.array([.48, .6, .46])
        result = review_alternatives(w, scores, False)
        self.assertGreater(result[1], result[0])
        pending = review_alternatives(w, scores, True)
        self.assertIsNone(prepared_choice(["a", "b", "c"], pending))
        clear = review_alternatives(w, np.array([.6, .48, .46]), True)
        np.testing.assert_array_equal(clear, [.6, 0., 0.])

    def test_prepared_choice_requires_a_clear_leader(self):
        choices = ["Nc3", "Nf3", "a3"]
        supported = np.array([.74, .23, .03])
        self.assertEqual(prepared_choice(choices, supported), "Nc3")
        self.assertIsNone(prepared_choice(choices, np.array([.51, .49, 0.])))
        self.assertIsNone(prepared_choice(choices, np.array([.4, .3, .3])))
        self.assertEqual(prepared_choice(choices, np.array([.9, .1, 0.])), "Nc3")

    def test_quiet_alternative_does_not_discourage_a_free_piece(self):
        board = line("e4", "e5", "Nf3", "Bc5").board
        moves = [board.parse_san(m) for m in ("Nxe5", "Nc3")]
        w = np.array([.45, .55])
        self.assertTrue(board.is_capture(moves[0]))
        with patch("bullet_net.tactical_balance", return_value=3):
            np.testing.assert_array_equal(adjust_exchanges(board, moves, w, np.array([.6, .6]), w), w)
        with patch("bullet_net.tactical_balance", return_value=0):
            self.assertLess(adjust_exchanges(board, moves, w, np.array([.6, .6]), w)[0], w[0])

    def test_prevent_supported_pawn_chase(self):
        from bullet_search import allows_pawn_chase, follow_through
        b = chess.Board("rn3rk1/pq2bppp/4pn2/1PP1N3/2Q5/6P1/1P2PP1P/RNB2RK1 b - - 0 13")
        moves = [b.parse_san(m) for m in ("a6", "Qd5")]
        w = np.array([.5, .5])
        self.assertTrue(allows_pawn_chase(b, moves[0]))
        self.assertFalse(allows_pawn_chase(b, moves[1]))
        self.assertLess(follow_through(b, moves, w, w, w, False)[0], .3)
        self.assertFalse(b.move_stack)
        self.assertTrue(allows_pawn_chase(b.mirror(), chess.Move.from_uci("a2a3")))

    def test_queen_under_attack_after_c6(self):
        from bullet_search import follow_through
        b = chess.Board("rn3rk1/1q2bppp/p1P1pn2/1P2N3/2Q5/6P1/1P2PP1P/RNB2RK1 b - - 0 14")
        moves = [b.parse_san(m) for m in ("axb5", "Qc7")]
        w, prior = np.array([.3, .7]), np.array([.001, .7])
        scores = np.array([.5, .51])
        revised = follow_through(b, moves, w, scores, prior, False)
        self.assertLess(revised[0], .1)
        np.testing.assert_array_equal(follow_through(b, moves, w, scores, prior, True), [0., 1.])
        np.testing.assert_array_equal(follow_through(b, moves, w, np.array([.6, .4]), prior, False), w)
        self.assertFalse(b.move_stack)

    def test_black_follows_g6_only_when_comparable(self):
        from bullet_search import follow_through
        b = line("e4", "g6", "Nc3").board
        moves = [b.parse_san(m) for m in ("Bg7", "d6")]
        w = np.array([.5, .5])
        self.assertGreater(follow_through(b, moves, w, w, w, False)[0], .5)
        np.testing.assert_array_equal(follow_through(b, moves, w, np.array([.3, .5]), w, True), w)

    def test_repertoire_adds_only_recurring_safe_lines(self):
        from bullet_search import include_repertoire
        b = line("f3", "e5").board
        moves = [b.parse_san(m) for m in ("e4", "g4", "d4", "Nc3")]
        selected = [0]
        include_repertoire(b, moves, selected, dict(e2e4=90, g2g4=30, d2d4=5, b1c3=4))
        self.assertEqual(selected, [0, 2])

    def test_repertoire_limits_extra_moves_by_frequency(self):
        from bullet_search import include_repertoire
        b = chess.Board()
        moves = list(b.legal_moves)
        selected = [0]
        include_repertoire(b, moves, selected, {m.uci(): i for i, m in enumerate(moves)})
        self.assertEqual(selected, [0, 19, 18, 17])

    def test_premoves_abstain_without_a_concrete_reason(self):
        bot = Bot("caruana", threads=1, seed=3)
        self.addCleanup(bot.close)
        self.assertEqual(plan_replies(bot, line("d4", "d5", "c4")), [])
        self.assertEqual(plan_replies(bot, line("e4", "c5")), [])
        plans = plan_replies(bot, line("e4"))
        self.assertTrue(any(p["trigger"] == "c7c5" and p["reason"] == "book" for p in plans))
        self.assertEqual(plans, plan_replies(bot, line("e4")))

    def test_premove_rejects_losing_checks_and_false_confidence(self):
        from bullet_search import preparation_reason
        before = line("e4", "e5", "Nf3", "Nc6", "Bc4").board
        trigger = before.parse_san("Nf6")
        after = before.copy()
        after.push(trigger)
        self.assertIsNone(preparation_reason(before, after, trigger, after.parse_san("Bxf7+"),
                                             .9, .95, .95, True))
        self.assertIsNone(preparation_reason(before, after, trigger, after.parse_san("d3"),
                                             .9, 1., .10, True))

    def test_contested_middlegame_recapture_waits_for_live_review(self):
        from bullet_search import preparation_reason
        before = line("e4", "c5", "Nf3", "d6", "d4").board
        before.fullmove_number = 15
        trigger = before.parse_san("cxd4")
        after = before.copy()
        after.push(trigger)
        self.assertTrue(after.is_legal(chess.Move.from_uci("d1d4")))
        with patch("bullet_net.tactical_balance", return_value=1):
            self.assertIsNone(preparation_reason(before, after, trigger, after.parse_san("Nxd4"),
                                                  .95, .95, .95, False))

    def test_conditional_sicilian_recapture(self):
        h = line("e4", "c5", "Nf3", "d6", "d4")
        bot = Bot("caruana", threads=1, seed=3)
        self.addCleanup(bot.close)
        before = h.board.fen(), bot.rng.getstate()
        lines = plan_replies(bot, h)
        self.assertIn(dict(trigger="c5d4", move="f3d4", reason="recapture"), lines)
        self.assertLessEqual(len(lines), 3)
        for plan in lines:
            board = h.board.copy()
            board.push_uci(plan["trigger"])
            board.push_uci(plan["move"])
        self.assertEqual(before, (h.board.fen(), bot.rng.getstate()))

    def test_uncertain_endgame_widens_only_safe_choices(self):
        prior = np.array([.55, .4, .05])
        scores = np.array([.7, .64, .50])
        uncertain = player_weights(prior, scores, .8, 0., prior, 1.)
        confident = player_weights(prior, scores, .8, 1., prior, 1.)
        self.assertGreater(uncertain[1], confident[1])
        self.assertEqual(uncertain[2], 0.)

    def test_scramble_uses_only_bullet_policy(self):
        h = History()
        moves = list(h.board.legal_moves)
        prior = np.full(len(moves), 1 / len(moves))
        bot = Mock()
        self.assertIs(review(bot, h, moves, prior, 1, True), prior)
        bot.policy.assert_not_called()

    def test_no_engine_even_with_obsolete_environment_setting(self):
        with patch.dict(os.environ, {"CARUANA_STOCKFISH": "/usr/games/stockfish"}), \
             patch("subprocess.Popen", side_effect=AssertionError("unexpected external engine")):
            bot = Bot("caruana", threads=1, seed=3)
            self.addCleanup(bot.close)
            h = line("e4", "c5", "Nf3", "d6", "d4", "cxd4", "Nxd4", "Nf6", "Nc3", "a6")
            move, _ = bot.choose(h, practice=True, base=60, clock=45)
            self.assertTrue(h.board.is_legal(move))
            move, info = bot.choose(line("f3", "e5", "g4"), practice=True, base=60, clock=2)
            self.assertEqual(move.uci(), "d8h4")
            self.assertEqual(info["think"], 0)


class BulletTechniqueTests(unittest.TestCase):
    def test_interrupted_development_and_pawn_break(self):
        from bullet_plans import intentions
        h = line('e4', 'g6', 'Nc3', 'd6', 'd4')
        b = h.board
        before = b.fen(), b.move_stack.copy()
        self.assertIn(b.parse_san('Bg7'), intentions(b))
        self.assertFalse(intentions(chess.Board(b.fen())))
        self.assertEqual(before, (b.fen(), b.move_stack))
        b = line('Nc3', 'd5').board
        self.assertIn(b.parse_san('e4'), intentions(b))
        b.push_san('g3')
        b.push_san('d4')
        self.assertNotIn(chess.Move.from_uci('e2e4'), intentions(b))

    def test_proven_mate_beats_material_and_restores_board(self):
        from bullet_plans import forcing_mates
        for fen, san in [
            ('5rk1/ppqn1p2/2pbr2Q/5N1n/8/2P3P1/PPB2PKP/R4R2 w - - 1 20', 'Ne7+'),
            ('5r2/2Q3p1/P6k/7p/4B2P/4P1P1/7K/5q2 b - - 4 48', 'Rf2+')]:
            b = chess.Board(fen)
            moves = list(b.legal_moves)
            weights = forcing_mates(b, moves, np.ones(len(moves)))
            self.assertEqual(weights[moves.index(b.parse_san(san))], 1.)
            self.assertEqual(b.fen(), fen)
        self.assertIsNone(forcing_mates(chess.Board(), [], np.array([])))

    def test_retrograde_consistency_for_both_sides(self):
        from bullet_endings import distance, technique
        rng = random.Random(935)
        for piece in (chess.PAWN, chess.ROOK, chess.QUEEN):
            for _ in range(250):
                b = chess.Board(None)
                for sq, kind, color in zip(rng.sample(range(64), 3),
                                           (6, 6, piece), (True, False, True)):
                    b.set_piece_at(sq, chess.Piece(kind, color))
                b.turn = rng.choice([True, False])
                if not b.is_valid() or b.is_game_over():
                    continue
                for board, side in [(b, True), (b.mirror(), False)]:
                    moves = list(board.legal_moves)
                    w = technique(board, moves, np.ones(len(moves)))
                    wins = []
                    for move in moves:
                        board.push(move)
                        wins.append(bool(distance(board, side)))
                        board.pop()
                    outcome = any(wins) if board.turn == side else all(wins)
                    self.assertEqual(outcome, bool(distance(board, side)), board.fen())
                    self.assertAlmostEqual(w.sum(), 1.)
                    self.assertTrue(all(wins[i] == outcome for i in np.flatnonzero(w)))

    def test_endgame_premoves_depend_on_the_actual_king_move(self):
        bot = Bot("caruana", threads=1, seed=3)
        self.addCleanup(bot.close)
        b = chess.Board("8/2P5/k1K5/8/8/8/8/8 b - - 0 52")
        state = bot.rng.getstate()
        for board, queen, rook, pawn in [(b, "a6a5", "a6a7", "c7c8"),
                                         (b.mirror(), "a3a4", "a3a2", "c2c1")]:
            h = History(board)
            with patch.object(bot.bullet_net, "policy", side_effect=AssertionError):
                plans = plan_replies(bot, h)
            # Don't simultaneously forecast two different promotions.
            self.assertEqual(plans, [dict(trigger=queen, move=pawn+"q", reason="promotion")])
            # The actual turn still gets the correct underpromotion.
            from bullet_search import ending_reply
            after = board.copy()
            after.push_uci(rook)
            self.assertEqual(ending_reply(after)[0].uci(), pawn+"r")
            self.assertEqual(h.board.fen(), board.fen())
            self.assertEqual(bot.rng.getstate(), state)
            self.assertEqual(plan_replies(bot, h, should_yield=lambda: True), [])

    def test_chain_depth_branching_and_yield(self):
        from bullet_search import extend_replies
        h = History(chess.Board("8/2P5/k1K5/8/8/8/8/8 b - - 0 52"))
        bot = Bot("caruana", threads=1, seed=3)
        self.addCleanup(bot.close)
        original = h.board.fen(), dict(h.seen), bot.rng.getstate()
        lines = plan_replies(bot, h)
        extend_replies(h, lines, 3, lambda: True)
        self.assertFalse(any("next" in line for line in lines))
        extend_replies(h, lines, 2)
        self.assertFalse(any("next" in line for line in lines))
        forced = History(chess.Board("k7/2P5/2K5/8/8/8/8/8 b - - 0 52"))
        lines = plan_replies(bot, forced)
        extend_replies(forced, lines, 3)
        self.assertEqual(lines, [dict(trigger="a8a7", move="c7c8r", reason="promotion",
                                     next=[dict(trigger="a7a6", move="c8a8", reason="mate")])])
        # Instant rook maneuvers used to change with each king destination.
        quiet = History(chess.Board("k7/8/8/8/4K3/8/8/7R b - - 0 52"))
        self.assertEqual(plan_replies(bot, quiet), [])
        self.assertEqual(original, (h.board.fen(), h.seen, bot.rng.getstate()))

    def test_chain_unique_recapture(self):
        from bullet_search import extend_replies
        h = line("e4", "e5", "Nf3", "Nc6", "d4")
        lines = [dict(trigger="e5d4", move="f3d4", reason="recapture")]
        extend_replies(h, lines, 2)
        self.assertIn(dict(trigger="c6d4", move="d1d4", reason="recapture"), lines[0]["next"])

    def test_endgame_preview_guards(self):
        from bullet_search import ending_reply, safe_ending_reply
        for fen, uci, reason in [
                ("8/8/8/8/4k3/4p3/8/4K3 w - - 0 52", "e1e2", "defense"),
                ("k7/2K5/8/8/8/8/8/7R w - - 98 52", "h1a1", "mate"),
                ("k7/8/8/3r4/2K5/8/8/7R w - - 0 52", "c4d5", "conversion")]:
            board = chess.Board(fen)
            move = board.parse_uci(uci)
            self.assertEqual(ending_reply(board), (move, reason))
            self.assertTrue(safe_ending_reply(History(board), move))
        race = chess.Board("8/2P5/8/k7/8/3K4/7p/8 w - - 0 52")
        self.assertFalse(safe_ending_reply(History(race), race.parse_uci("c7c8q")))
        board = chess.Board("1k6/8/2K5/8/8/8/8/7R w - - 0 52")
        move = board.parse_uci("h1a1")
        h = History(board)
        self.assertTrue(safe_ending_reply(h, move))
        h.seen[child(h, move).board._transposition_key()] = 2
        self.assertFalse(safe_ending_reply(h, move))
        board.halfmove_clock = 97
        # Mate on halfmove 100 takes precedence over a draw claim.
        self.assertTrue(safe_ending_reply(History(board), move))
        board.halfmove_clock = 98
        self.assertFalse(safe_ending_reply(History(board), move))
        self.assertIsNone(ending_reply(chess.Board("8/8/8/8/4k3/4p3/8/3K4 w - - 0 52")))

    def test_pawn_stalemate_requires_rook_promotion(self):
        from bullet_endings import technique
        b = chess.Board('8/k1P5/2K5/8/8/8/8/8 w - - 0 1')
        moves = [b.parse_san(m) for m in ['c8=Q', 'c8=R']]
        b.push(moves[0])
        self.assertTrue(b.is_stalemate())
        b.pop()
        np.testing.assert_array_equal(technique(b, moves, np.array([.99, .01])), [0., 1.])

    def test_discovered_check_picks_up_queen(self):
        from bullet_plans import checking_fork, guard_queen
        b = chess.Board('2kr1b1r/1b3Ppp/p3R3/3p4/1p1N4/3B3Q/2PK2PP/q2R4 b - - 2 21')
        moves = [b.parse_san(m) for m in ['Qxd4', 'Qc3+']]
        self.assertTrue(checking_fork(b, moves[0]))  # Re4+ uncovers the diagonal from h3
        self.assertFalse(checking_fork(b, moves[1]))
        weights = guard_queen(b, moves, np.array([.92, .08]), np.array([.392, .249]),
                              np.array([.457, .543]))
        self.assertEqual(weights[1], 1.)
        self.assertFalse(b.move_stack)

    def test_forced_evasion_without_inference(self):
        from bullet_net import BulletNet
        board = chess.Board('7k/8/6K1/8/8/8/8/7R b - - 0 1')
        with patch('bullet_net.describe', side_effect=AssertionError('unneeded inference')):
            moves, weights, raw = BulletNet.policy(None, board, .01, include_raw=True)
        self.assertEqual(moves, [board.parse_san('Kg8')])
        np.testing.assert_array_equal(weights, [1.])
        np.testing.assert_array_equal(raw, weights)

    def test_check_does_not_remove_discovery_next_turn(self):
        from bullet_plans import guard_queen
        b = chess.Board('2kr1b1r/1b3Ppp/p3R3/3p4/1p1N4/2qB3Q/2P1K1PP/3R4 b - - 4 22')
        moves = [b.parse_san(m) for m in ['Qxd4', 'Kb8']]
        weights = guard_queen(b, moves, np.array([.95, .05]), np.array([.331, .155]),
                              np.array([.978, .001]))
        np.testing.assert_array_equal(weights, [0., 1.])


class Bullet24Tests(unittest.TestCase):
    def test_blockade_must_survive_knight_check(self):
        from bullet_search import promotion_defense
        # v23 game four. Rxc5 f8=Q+, Rf8 Nd7+ and Kc7 Ne6+ all cost a rook.
        board = chess.Board('1kr5/1b3Ppp/p7/2Np4/1p6/3B4/2P1K1PP/3R4 b - - 0 28')
        moves = [board.parse_san(m) for m in ('Rxc5','Rf8','Kc7','Ka7')]
        weights = np.array([.6,.2,.1,.1])
        np.testing.assert_allclose(promotion_defense(board,moves,weights,np.zeros(4)),[0,0,0,1])
        # Do not surrender a better counterattack on a static warning alone.
        result = promotion_defense(board,moves,weights,np.array([.9,.8,.7,.1]))
        np.testing.assert_allclose(result,weights)
        self.assertFalse(board.move_stack)

    def test_capture_final_pawn_with_own_pawns(self):
        from bullet_search import last_pawn
        board = chess.Board('8/8/7p/5K2/2k3P1/4Q2P/8/8 w - - 9 68')
        moves = [board.parse_san(m) for m in ('Qe6+','Qxh6')]
        np.testing.assert_allclose(last_pawn(History(board),moves,np.array([.9,.1])),[0,1])

    def test_long_interruption_and_threat(self):
        from bullet_plans import intentions
        b = line('e4','g6','Nc3','d6','d4','Nf6','Nf3','a6','Be3').board
        plan = b.parse_san('Bg7')
        self.assertIn(plan,intentions(b))
        self.assertNotIn(plan,intentions(b.copy(stack=7)))
        b.push_san('b6')
        b.push_san('Bb5+')
        self.assertTrue(b.is_check())
        self.assertFalse(intentions(b))


class BulletAttentionTests(unittest.TestCase):
    def test_toby_overlap_clock_budget_and_scramble(self):
        h = History(chess.Board("r1bq1rk1/pp3ppp/2nbpn2/2pp4/2PP4/2NBPN2/PP3PPP/R1BQ1RK1 w - - 0 10"))
        bot = Bot("caruana", threads=1, seed=3)
        self.addCleanup(bot.close)
        bot.toby = Mock()
        request = bot.toby.submit.return_value
        request.result.side_effect = lambda moves: np.full(len(moves), 1 / len(moves))
        request.used = True
        events = []
        policy = bot.policy

        def local(history):
            self.assertTrue(bot.toby.submit.called)
            self.assertFalse(request.result.called)
            events.append("policy")
            return policy(history)

        with patch.object(bot, "policy", side_effect=local):
            move, info = bot.choose(h, practice=True, clock=8, base=60, opponent_clock=12)
        self.assertEqual(events, ["policy"])
        self.assertTrue(h.board.is_legal(move))
        self.assertTrue(info["toby_used"])
        self.assertAlmostEqual(bot.toby.submit.call_args.kwargs["timeout"], .28)
        self.assertEqual(bot.toby.submit.call_args.args[3], 12)
        request.result.assert_called_once()
        self.assertLess(info["think"], 8 / 24)
        bot.toby.reset_mock()
        _, info = bot.choose(h, practice=True, clock=5, base=60)
        bot.toby.submit.assert_not_called()
        self.assertFalse(info["toby_used"])


    def test_toby_coverage_stops_early_and_skips_hanging_queen(self):
        from bullet_search import widen_bullet_review
        b = chess.Board("rnbqkb1r/pppp1ppp/5n2/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 2 12")
        moves = [b.parse_san(m) for m in ("Nc3", "d3", "Qh5", "Nf3", "Bc4", "d4")]
        def widen(policy):
            selected = [0, 1]
            vote = np.array(policy)
            widen_bullet_review(b, moves, selected, vote, vote, vote)
            return selected
        self.assertEqual(widen([.6, .32, .04, .02, .01, .01]), [0, 1])
        choices = widen([.22, .21, .19, .17, .11, .10])
        self.assertNotIn(2, choices)
        self.assertIn(3, choices)
        self.assertLessEqual(len(choices), 5)
        self.assertFalse(b.move_stack)

    def test_bullet_temperature_only_changes_ordinary_draws(self):
        h = History(chess.Board("r1bq1rk1/pp3ppp/2nbpn2/2pp4/2PP4/2NBPN2/PP3PPP/R1BQ1RK1 w - - 0 10"))
        moves = [h.board.parse_san(m) for m in ("cxd5", "dxc5", "e4")]
        weights = np.array([.8, .2, 0.])
        args = Mock(), h, moves, weights, 8, False, weights
        with patch("bullet_search._review_candidates", return_value=weights):
            actual = review(*args)
            np.testing.assert_array_equal(review(*args, preparing=True), weights)
        self.assertAlmostEqual(actual[0] / actual[1], 4 ** (1 / 1.2))
        self.assertEqual(actual[2], 0.)
        self.assertAlmostEqual(actual.sum(), 1.)

    def test_premature_break_survives_shortlist_but_still_gets_reviewed(self):
        h = History(chess.Board("r1bq1rk1/pp3ppp/2nbpn2/2pp4/2PP4/2NBPN2/PP3PPP/R1BQ1RK1 w - - 0 10"))
        moves = [h.board.parse_san(m) for m in ("cxd5", "dxc5", "e4")]
        instinct = np.array([.6, .4, 0.])
        raw = np.array([.45, .35, .20])
        bot = Mock()
        bot.policy.return_value = moves, np.array([.58, .419, .001]), 0

        def pick(score, preparing=False):
            values = dict(zip(moves, [.55, .54, score]))
            def evaluate_moves(bot, history, candidates, deep):
                return np.array([values[m] for m in candidates])
            with patch("bullet_search.evaluate", side_effect=evaluate_moves):
                return review(bot, h, moves, instinct, 8, False, raw, preparing=preparing)

        weights = pick(.41)
        self.assertGreater(weights[2], .05)
        self.assertLess(weights[2], weights[0])
        self.assertAlmostEqual(weights.sum(), 1.)
        self.assertEqual(pick(.25)[2], 0.)
        self.assertEqual(pick(.41, preparing=True)[2], 0.)
        self.assertFalse(h.board.move_stack)

    def test_omitted_idea_skips_hanging_queen(self):
        from bullet_plans import omitted_idea
        b = chess.Board("rnbqkb1r/pppp1ppp/5n2/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 2 12")
        moves = [b.parse_san(m) for m in ("Nc3", "Qh5", "d4")]
        raw = np.array([.15, .55, .30])
        self.assertEqual(omitted_idea(b, moves, [0], raw, set(moves)), 2)
        self.assertIsNone(omitted_idea(b, moves, [0, 2], raw, set(moves)))
        self.assertFalse(b.move_stack)

    def test_tempting_pawn_push_can_miss_a_stronger_continuation(self):
        from bullet_plans import first_impression
        b = chess.Board("r2q1rk1/pp1bbppp/2n1pn2/2pp4/3P4/2PBPN2/PP1N1PPP/R1BQR1K1 b - - 0 12")
        moves = [b.parse_san(m) for m in ("Qc7", "c4", "a6")]
        weights = np.array([.85, .15, 0.])
        scores = np.array([.52, .42, .41])
        strategic = np.array([.53, .10, .20])
        context = np.array([.11, .19, .40])

        def pick(pressure):
            return first_impression(b, moves, weights, scores, strategic, context, set(), pressure)

        calm, rushed = pick(0.), pick(1.)
        self.assertGreater(calm[1], weights[1])
        self.assertGreater(rushed[1], calm[1])
        self.assertEqual(rushed[2], 0.)
        self.assertAlmostEqual(rushed.sum(), 1.)
        self.assertFalse(b.move_stack)
        np.testing.assert_array_equal(weights, [.85, .15, 0.])
        scores[1] = .34
        np.testing.assert_array_equal(pick(1.), weights)

    def test_pressure_cannot_promote_a_hanging_queen(self):
        from bullet_plans import first_impression
        b = chess.Board("rnbqkb1r/pppp1ppp/5n2/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 2 12")
        moves = [b.parse_san(m) for m in ("Nc3", "Qh5")]
        w = np.array([.9, .1])
        vote = np.array([.4, .6])
        actual = first_impression(b, moves, w, np.array([.6, .5]), vote, vote, {moves[1]}, 1.)
        np.testing.assert_array_equal(actual, w)

    def test_hidden_mating_sacrifice_depends_on_clock_and_recognition(self):
        # Qg8+ Rxg8 Nf7#. A natural alternative is the immediate Nf7+.
        h = History(chess.Board("5r1k/pp4pp/7N/8/2Q5/8/PPP2PPP/R5K1 w - - 0 25"))
        moves = [h.board.parse_san(m) for m in ("Nf7+", "Ng4", "Qg8+")]
        prior = np.array([.65, .30, .05])
        bot = Mock()
        bot.policy.return_value = moves, prior, 0
        with patch("bullet_search.evaluate", return_value=np.array([.6, .55])):
            long = review(bot, h, moves, prior, 30, False, prior)
            short = review(bot, h, moves, prior, 8, False, prior)
            rush = review(bot, h, moves, prior, 2, False, prior)
            noticed = review(bot, h, moves, prior, 2, False, prior[::-1])
            preview = review(bot, h, moves, prior, 8, False, prior, preparing=True)
        for exact in (long, noticed, preview):
            np.testing.assert_array_equal(exact, [0., 0., 1.])
        self.assertGreater(short[0], 0.)
        self.assertGreater(short[2], rush[2])
        self.assertGreater(rush[2], 0.)
        self.assertAlmostEqual(short.sum(), 1.)
        self.assertAlmostEqual(rush.sum(), 1.)
        self.assertFalse(h.board.move_stack)


class QuietPreferenceTests(unittest.TestCase):
    def test_knight_route_after_an_interruption_for_both_colors(self):
        from bullet_plans import quiet_preferences
        start = chess.Board("6k1/p6p/8/4P3/8/2N5/7P/6K1 w - - 0 20")
        for b in (start.copy(), start.mirror()):
            flip = not b.turn
            def move(uci):
                m = chess.Move.from_uci(uci)
                if flip:
                    m = chess.Move(chess.square_mirror(m.from_square), chess.square_mirror(m.to_square))
                self.assertTrue(b.is_legal(m))
                return m

            for uci in ("c3e4", "a7a6", "h2h3", "h7h6"):
                b.push(move(uci))
            moves = [move(uci) for uci in ("e4d6", "h3h4", "e4c3")]
            w = np.full(3, 1/3)
            before = b.fen(), b.move_stack.copy()
            result = quiet_preferences(b, moves, w, np.full(3, .5), w)
            self.assertGreater(result[0], result[1])
            self.assertLess(result[2], result[1])
            self.assertAlmostEqual(result.sum(), 1.)
            self.assertEqual(before, (b.fen(), b.move_stack))
            np.testing.assert_allclose(quiet_preferences(b.copy(stack=False), moves, w,
                                                         np.full(3, .5), w), w)

    def test_knight_route_reconsiders_opponent_response(self):
        from bullet_plans import quiet_origins, quiet_route
        b = chess.Board("6k1/p1p4p/8/4P3/8/2N5/7P/6K1 w - - 0 20")
        for san in ("Ne4", "a6", "h3", "h6"):
            b.push_san(san)
        # The c-pawn can challenge d6.
        self.assertEqual(quiet_route(b, b.parse_san("Nd6"), quiet_origins(b)), 1.)
        b.pop()
        b.push_san("c5")
        self.assertGreater(quiet_route(b, b.parse_san("Nd6"), quiet_origins(b)), 1.)

    def test_pinned_pawn_cannot_support_an_outpost(self):
        from bullet_plans import knight_outpost
        board = chess.Board("4r1k1/8/8/4P3/8/8/8/4K3 w - - 0 20")
        self.assertFalse(knight_outpost(board, chess.D6))
        board.remove_piece_at(chess.E8)
        self.assertTrue(knight_outpost(board, chess.D6))

    def test_review_uses_recent_route_only_for_confirmed_middlegame_turn(self):
        h = History(chess.Board("r4rk1/pp4pp/8/4P3/8/2N5/PP4PP/R4RK1 w - - 0 20"))
        for san in ("Ne4", "a6", "h3", "h6"):
            h.push(h.board.parse_san(san))
        moves = [h.board.parse_san(m) for m in ("Nd6", "h4", "Nc3")]
        bot = Mock()
        prior = np.full(3, 1/3)
        bot.policy.return_value = moves, prior, 0
        with patch("bullet_search.evaluate", return_value=np.full(3, .5)):
            weights = review(bot, h, moves, prior, 30, False, prior)
            preview = review(bot, h, moves, prior, 30, False, prior, preparing=True)
        self.assertGreater(weights[0], weights[1])
        self.assertLess(weights[2], weights[1])
        np.testing.assert_allclose(preview, prior)

    def test_return_when_chased_or_attacking_a_new_target(self):
        from bullet_plans import quiet_origins, quiet_route
        for reply in ("f5", "b5"):
            b = chess.Board("6k1/pp3p1p/8/4P3/8/2N5/7P/6K1 w - - 0 20")
            for san in ("Ne4", "a6", "h3", reply):
                b.push_san(san)
            self.assertEqual(quiet_route(b, b.parse_san("Nc3"), quiet_origins(b)), 1.)

    def test_quiet_vote_fades_near_clock_and_score_boundaries(self):
        from bullet_plans import quiet_preferences
        b = chess.Board()
        moves = [b.parse_san(m) for m in ("e4", "d4")]
        weights = np.array([.5, .5])
        def choice(gap, seconds):
            return quiet_preferences(b, moves, weights, np.array([.5, .5-gap]),
                                     np.array([.2, .8]), seconds=seconds)[1]
        self.assertAlmostEqual(choice(.04, 30), .5)
        self.assertLess(choice(.03999, 30), .502)
        self.assertGreater(choice(.02, 30), choice(.03, 30))
        self.assertEqual(choice(0., 10), .5)
        self.assertLess(choice(0., 10.001), .501)
        self.assertGreater(choice(0., 15), choice(0., 12))

    def test_preventing_knight_entry_is_a_real_alternative(self):
        from bullet_plans import quiet_preferences
        board = chess.Board("r1bq1rk1/pp2ppbp/2np1np1/2p5/2P1P3/2NP1N2/PP3PPP/R1BQKB1R w KQ - 0 10")
        moves = [board.parse_san(m) for m in ("Be2", "h3", "a4")]
        weights = np.array([.78, .20, .02])
        scores = np.array([.40, .40, .30])
        strategic = np.array([.70, .16, .01])
        raw = np.array([.03, .10, .45])
        old = quiet_preferences(board, moves, weights, scores, strategic)
        result = quiet_preferences(board, moves, weights, scores, strategic, raw=raw)
        self.assertGreater(result[1], old[1])  # h3 covers g4 against ...Ng4
        self.assertLess(result[0], old[0])
        self.assertEqual(result.argmax(), 0)
        self.assertEqual(result[2], weights[2])
        self.assertAlmostEqual(result.sum(), 1.)
        self.assertFalse(board.move_stack)

    def test_context_distinguishes_open_file_from_unexplained_pawn_move(self):
        from bullet_plans import quiet_preferences
        board = chess.Board("r2q1rk1/pp2bppp/2n1pn2/3p4/3P4/2N1PN2/PP1QBPPP/R4RK1 w - - 0 14")
        moves = [board.parse_san(m) for m in ("Rac1", "Rfc1", "g3")]
        scores = np.full(3, .50)
        weights = np.array([.6, .3, .1])
        strategic = np.array([.26, .14, .11])
        old = quiet_preferences(board, moves, weights, scores, strategic)
        result = quiet_preferences(board, moves, weights, scores, strategic,
                                   raw=np.array([.16, .26, .002]))
        self.assertGreater(result[1], old[1])
        self.assertLess(result[2], old[2])
        self.assertAlmostEqual(result.sum(), 1.)
        np.testing.assert_array_equal(weights, [.6, .3, .1])

    def test_context_cannot_restore_an_excluded_move_or_reward_an_idle_step(self):
        from bullet_plans import quiet_preferences
        board = chess.Board("r2q1rk1/pp2bppp/2n1pn2/3p4/3P4/2N1PN2/PP1QBPPP/R4RK1 w - - 0 14")
        moves = [board.parse_san(m) for m in ("Rac1", "Rfc1", "g3")]
        weights = np.array([.8, 0., .2])
        scores = np.full(3, .5)
        result = quiet_preferences(board, moves, weights, scores, weights,
                                   raw=np.array([.05, .5, .45]))
        np.testing.assert_allclose(result, weights)

    def test_quiet_vote_leaves_captures_and_exclusions_alone(self):
        from bullet_plans import quiet_preferences
        board = line("e4", "e5", "Nf3", "Nc6").board
        moves = [board.parse_san(m) for m in ("Bc4", "Bb5", "Nxe5", "d3")]
        w = np.array([.5, .3, .2, 0.])
        vote = np.array([.1, .3, .5, .1])
        new = quiet_preferences(board, moves, w, np.full(4, .5), vote)
        self.assertGreater(new[1], new[0])
        np.testing.assert_array_equal(new[2:], w[2:])
        self.assertAlmostEqual(new.sum(), 1)
        self.assertEqual(len(board.move_stack), 4)

    def test_position_model_cannot_promote_a_sacrifice_over_check(self):
        from bullet_plans import quiet_preferences
        board = chess.Board("r1b3k1/pp3ppp/3R4/8/P6r/6KP/1P2q1P1/R1B5 b - - 1 25")
        moves = [board.parse_san(m) for m in ("Qe5+", "Qe7", "Bxh3", "Be6")]
        weights = np.array([.4,.4,.1,.1])
        vote = np.array([.1,.1,.7,.1])
        new = quiet_preferences(board, moves, weights, np.full(4,.5), vote)
        np.testing.assert_array_equal(weights,new)
        self.assertFalse(board.move_stack)

    def test_do_not_ignore_attack_on_knight(self):
        from bullet_plans import quiet_preferences
        board = chess.Board("r4rk1/p4pbp/2p3p1/5q2/2n2p2/7P/P3QPP1/2B2RK1 b - - 1 25")
        moves = [board.parse_san(m) for m in ("Ne5", "Rfe8", "Nd6", "Nb6")]
        weights = np.array([.6,.02,.2,.18])
        vote = np.array([.1,.7,.1,.1])
        for raw in (None, vote):
            new = quiet_preferences(board, moves, weights, np.array([.5,.5,.5,.3]), vote, raw=raw)
            self.assertEqual(new[1], weights[1])
            self.assertEqual(new[3], weights[3])
            self.assertAlmostEqual(new.sum(), 1)
