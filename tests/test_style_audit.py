"""Regression cases for style-frequency and conditional-success diagnostics."""

import unittest

import chess

from tools.style_audit import (
    Reference,
    credibility,
    features,
    interval,
    profile_summary,
)


class StyleTests(unittest.TestCase):
    def test_gate_requires_evidence(self) -> None:
        reference = Reference(1000, 400, 200)
        for data, expected in [
            (Reference(100, 0, 0), "insufficient"),
            (Reference(100, 40, 20), "compatible"),
            (Reference(100, 40, 1), "outside"),
            (Reference(100, 90, 45), "outside"),
        ]:
            result = credibility(data, reference)
            self.assertEqual(result["status"], expected)
            self.assertEqual(result["passed"], expected == "compatible")
        self.assertFalse(credibility(reference, None)["passed"])
        self.assertEqual(interval(0, 0), (0, 1))

    def test_offer(self) -> None:
        board = chess.Board()
        for uci in ("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6"):
            board.push_uci(uci)
        # A bishop for a pawn taken by a king is outside the cheaper-attacker definition.
        self.assertFalse(features(board, board.parse_uci("c4f7"))["offer"])
        board = chess.Board("4k3/8/2p5/8/8/8/8/3RK3 w - - 0 17")
        move = board.parse_uci("d1d5")
        self.assertTrue(features(board, move)["offer"])
        self.assertEqual(board.ply(), 32)

    def test_split_and_conditional_success(self) -> None:
        row = {
            "profile": "tal",
            "fen": "4k3/8/2p5/8/8/8/8/3RK3 w - - 0 17",
            "move": "d1d5",
            "game": 1,
            "think_time": 1.0,
            "loss": 30,
        }
        rows = [row, row | {"loss": 31}, row | {"fen": row["fen"].replace("17", "16")}]
        result = profile_summary(rows, "tal", 2000)
        self.assertEqual(result["moves_from_9"], 3)
        check = result["credibility"]["sound_given_attempt"]["bot"]
        self.assertEqual((check["k"], check["n"]), (1, 2))
        self.assertFalse(result["credibility"]["passed"])
