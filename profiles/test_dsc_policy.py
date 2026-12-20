import math
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import chess

from .dsc_policy import ARTIFACT_ID, MODEL_ID, DSCPolicy, _check_artifact
from .history import HISTORY_PLIES, replay_position


LINE = ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6", "b5a4",
        "g8f6", "e1g1", "f8e7", "f1e1", "b7b5", "a4b3", "d7d6", "c2c3"]


class ProbeDSC:
    model_id = ARTIFACT_ID
    uses_history = True

    def __init__(self):
        self.calls = []
        self.bad_output = None

    def predict(self, board, **kwargs):
        self.calls.append((board, kwargs))
        legal = tuple(move.uci() for move in board.legal_moves)
        probs = {move: 1.0 / len(legal) for move in legal}
        mover, opponent = ("white_elo", "black_elo") if board.turn else ("black_elo", "white_elo")
        inputs = SimpleNamespace(
            fen=board.fen(), history_boards=min(HISTORY_PLIES, len(board.move_stack)),
            time_control=kwargs["time_control"], rating_system=kwargs["rating_system"], venue=kwargs["venue"],
            elo_mover=kwargs[mover], elo_opponent=kwargs[opponent],
        )
        if self.bad_output == "missing-move":
            probs.pop(legal[0])
        elif self.bad_output == "not-finite":
            probs[legal[0]] = math.nan
        elif self.bad_output == "bad-mass":
            probs[legal[0]] = 0.9
        elif self.bad_output == "history-drift":
            inputs.history_boards = 0
        elif self.bad_output == "time-drift":
            inputs.time_control = "classical"
        return SimpleNamespace(moves=probs, inputs=inputs)


class DSCPolicyTest(unittest.TestCase):
    def test_one_call_and_explicit_context_for_both_mover_colors(self):
        probe = ProbeDSC()
        policy = DSCPolicy(model=probe)
        for n, mode in ((2, "rapid"), (15, "bullet")):
            board = replay_position(chess.STARTING_FEN, LINE[:n])
            position = (board.fen(), tuple(board.move_stack))
            before = len(probe.calls)
            result = policy.predict(board, time_control=mode, mover_elo=2530, opponent_elo=2400)
            self.assertEqual((board.fen(), tuple(board.move_stack)), position)
            self.assertEqual(len(probe.calls), before + 1)
            kwargs = probe.calls[-1][1]
            self.assertEqual((kwargs["white_elo"], kwargs["black_elo"]),
                             (2530, 2400) if board.turn else (2400, 2530))
            self.assertEqual((kwargs["rating_system"], kwargs["venue"]), ("other", "online"))
            self.assertEqual(result.history_plies, min(n, HISTORY_PLIES))
            self.assertEqual((result.time_control, result.model_id), (mode, MODEL_ID))
            self.assertAlmostEqual(sum(math.exp(p) for p in result.log_priors.values()), 1)

    def test_bare_fen_stays_on_same_model_and_reports_no_history(self):
        board = chess.Board(replay_position(chess.STARTING_FEN, LINE[:2]).fen())
        probe = ProbeDSC()
        result = DSCPolicy(model=probe).predict(board, time_control="classical",
                                               rating_system="fide", venue="otb")
        self.assertEqual(result.model_id, MODEL_ID)
        self.assertEqual(result.history_plies, 0)
        self.assertEqual(len(probe.calls), 1)
        self.assertIsNone(probe.calls[0][1]["use_history"])

    def test_fail_closed_before_forward_on_invalid_context(self):
        probe = ProbeDSC()
        policy = DSCPolicy(model=probe)
        board = chess.Board()
        for kwargs in ({"time_control": None}, {"time_control": "auto"},
                       {"rating_system": "chesscom"}, {"venue": "remote"},
                       {"mover_elo": math.nan}, {"opponent_elo": True}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                policy.predict(board, **({"time_control": "bullet"} | kwargs))
        with self.assertRaises(TypeError):
            policy.predict(board)
        for position in (chess.Board(chess960=True), chess.Board(None),
                         replay_position(chess.STARTING_FEN, ["f2f3", "e7e5", "g2g4", "d8h4"])):
            with self.subTest(fen=position.fen()), self.assertRaises(ValueError):
                policy.predict(position, time_control="bullet")
        self.assertEqual(probe.calls, [])

    def test_invalid_engine_or_probabilities_do_not_fall_back(self):
        with self.assertRaises(RuntimeError):
            DSCPolicy(model=SimpleNamespace(model_id="dsc-23m-fen-v1", uses_history=False))
        with self.assertRaises(FileNotFoundError):
            DSCPolicy(model_dir=Path(__file__).parent / "fixture-dsc-does-not-exist")
        with self.assertRaisesRegex(RuntimeError, "Checksum mismatch"):
            _check_artifact(Path(__file__), "0" * 64)
        board = replay_position(chess.STARTING_FEN, LINE[:2])
        probe = ProbeDSC()
        policy = DSCPolicy(model=probe)
        for damage in ("missing-move", "not-finite", "bad-mass", "history-drift", "time-drift"):
            probe.bad_output = damage
            before = len(probe.calls)
            with self.subTest(damage=damage), self.assertRaises(RuntimeError):
                policy.predict(board, time_control="bullet")
            self.assertEqual(len(probe.calls), before + 1)

    @unittest.skipUnless(os.getenv("REAL_DSC") == "1", "requires published DSC-23M weights")
    def test_real_cpu_outputs_legal_probability_and_one_forward_per_position(self):
        import torch

        torch.set_num_threads(1)
        policy = DSCPolicy()
        opening = replay_position(chess.STARTING_FEN, LINE[:2])
        midgame = replay_position(chess.STARTING_FEN, LINE)
        en_passant = chess.Board("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1")
        castle = chess.Board("4k2r/8/8/8/8/8/8/4K3 b k - 0 1")
        promotion = chess.Board("4k3/P7/8/8/8/8/8/4K3 w - - 0 1")
        with patch.object(policy._model.model, "forward", wraps=policy._model.model.forward) as forward:
            for board, mode, special in ((opening, "rapid", None), (midgame, "bullet", None),
                                         (en_passant, "rapid", "e5d6"), (castle, "bullet", "e8g8"),
                                         (promotion, "blitz", "a7a8n")):
                result = policy.predict(board, time_control=mode)
                self.assertEqual(set(result.log_priors), {move.uci() for move in board.legal_moves})
                self.assertAlmostEqual(sum(math.exp(p) for p in result.log_priors.values()), 1, places=5)
                self.assertEqual(result.history_plies, min(len(board.move_stack), HISTORY_PLIES))
                if special:
                    self.assertIn(special, result.log_priors)
            self.assertEqual(forward.call_count, 5)
