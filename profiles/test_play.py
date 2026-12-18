import unittest
from types import SimpleNamespace
from unittest.mock import patch

import chess

from .history import replay_position
from .play import play
from .practice import PracticeProfiles


class ScriptedOpponent:
    def __init__(self, moves):
        self.moves = iter(moves)
        self.seen = []

    def pick(self, board, profile, *, rng=None, mode="signature"):
        self.seen.append((profile, tuple(move.uci() for move in board.move_stack), mode))
        return SimpleNamespace(choice=SimpleNamespace(move=chess.Move.from_uci(next(self.moves))))


class SoloPlay(unittest.TestCase):
    def test_white_accepts_san_uci_and_preserves_history(self):
        board = chess.Board()
        runner = ScriptedOpponent(["e7e5", "b8c6"])
        user = iter(["0000", "e4", "g1f3", "moves", "quit"])
        output = []
        result = play(board, "tal", chess.WHITE, runner,
                      read=lambda _: next(user), write=output.append)
        self.assertIsNone(result)
        self.assertEqual(runner.seen, [
            ("tal", ("e2e4",), "signature"),
            ("tal", ("e2e4", "e7e5", "g1f3"), "signature"),
        ])
        self.assertEqual(len(board.move_stack), 4)
        self.assertIn("1. e4 e5 2. Nf3 Nc6", output)
        self.assertTrue(any("Illegal or invalid move" in msg for msg in output))

    def test_black_side_and_checkmate_stop_without_extra_prompt(self):
        runner = ScriptedOpponent(["f2f3", "g2g4"])
        user = iter(["e5", "Qh4#"])
        board = chess.Board()
        output = []
        result = play(board, "hiraku", chess.BLACK, runner,
                      read=lambda _: next(user), write=output.append)
        self.assertEqual(result.winner, chess.BLACK)
        self.assertEqual(output[-1], "0-1 (checkmate)")
        self.assertIn("h g f e d c b a", output[2])
        self.assertEqual(runner.seen[0], ("hiraku", (), "signature"))

    def test_native_runner_keeps_resumed_history_without_subprocess(self):
        class Policy:
            def logits(self, profile, fen, *, history, use_opening_cache):
                self.seen = (profile, history, use_opening_cache)
                return {move.uci(): 0 if move.uci() == "e7e5" else -10
                        for move in chess.Board(fen).legal_moves}

        policy = Policy()
        board = replay_position(chess.STARTING_FEN, ["e2e4"])
        with (PracticeProfiles(policy=policy) as runner,
              patch("subprocess.Popen", side_effect=AssertionError("No subprocess needed"))):
            play(board, "tal", chess.WHITE, runner, read=lambda _: "quit", write=lambda _: None)
        self.assertEqual(policy.seen, ("tal", (chess.STARTING_FEN, ("e2e4",)), False))
        self.assertEqual([move.uci() for move in board.move_stack], ["e2e4", "e7e5"])
