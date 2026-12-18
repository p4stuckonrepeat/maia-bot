import unittest
from unittest.mock import patch

import chess

from profiles.history import history_for_board, position_history, replay_position


def game(moves):
    return replay_position(chess.STARTING_FEN, moves.split())


class PositionHistory(unittest.TestCase):
    def test_exact_window_and_input_unchanged(self):
        board = game("e2e4 e7e5 g1f3 b8c6 f1b5 a7a6 b5a4 g8f6 e1g1 f8e7")
        replay = chess.Board()
        full = [replay.fen()]
        for move in board.move_stack:
            replay.push(move)
            full.append(replay.fen())
        history = history_for_board(board)
        reported, positions = position_history(board.fen(), history)
        self.assertEqual(len(history[1]), 7)
        self.assertEqual([b.fen() for b in positions], full[-8:])
        self.assertEqual(reported.fen(), full[-1])
        self.assertEqual(len(board.move_stack), 10)

    def test_mismatch_and_illegal_history_rejected(self):
        with self.assertRaises(ValueError):
            position_history(chess.STARTING_FEN, (chess.STARTING_FEN, ("e2e4",)))
        for uci in ("0000", "e2e5"):
            with self.subTest(uci=uci), self.assertRaises(ValueError):
                position_history(chess.STARTING_FEN, (chess.STARTING_FEN, (uci,)))

    def test_transposed_history_has_distinct_cache_key_and_tokens(self):
        import torch
        from maia3.dataset import get_historical_tokens, tokenize_board
        from maia3.uci import Maia3UCIEngine, parse_args
        from profiles.policy import Policy

        a = game("g1f3 g8f6 b1c3 b8c6")
        b = game("b1c3 b8c6 g1f3 g8f6")
        self.assertEqual(a.fen(), b.fen())
        fen = a.fen()
        cached = {"c3b1": 0.0}
        p = Policy()
        p.openings = {"tal": {fen.rsplit(" ", 2)[0]: cached}}
        engine = Maia3UCIEngine(parse_args(["--model", "maia3-79m", "--device", "cpu"]))
        batches = []

        def dummy_model(tokens, *elos):
            batches.append(tokens.clone())
            return torch.zeros((1, len(engine.idx_to_move))), None, None

        engine.model = dummy_model
        with patch.object(p, "load", return_value=engine):
            self.assertEqual(p.logits("tal", fen), cached)
            self.assertFalse(batches)
            pa = p.logits("tal", fen, history_for_board(a))
            p.logits("tal", fen, history_for_board(b))
            self.assertEqual(p.logits("tal", fen, history_for_board(a)), pa)
            self.assertEqual(len(batches), 2)
            self.assertFalse(torch.equal(*batches))
            self.assertEqual(set(pa), {m.uci() for m in a.legal_moves})

            black = game("e2e4")
            naked = p.logits("tal", black.fen(), use_opening_cache=False)
            exact = p.logits("tal", black.fen(), history_for_board(black))
            self.assertEqual(set(naked), {m.uci() for m in black.legal_moves})
            self.assertEqual(set(exact), set(naked))
            for tensor, positions in zip(batches[2:], ([black], [chess.Board(), black])):
                self.assertTrue(torch.equal(tensor[0], get_historical_tokens(
                    [tokenize_board(pos) for pos in positions], engine.cfg,
                    0.0, 0.0, 0.0, 0.0)))
