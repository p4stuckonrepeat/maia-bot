import unittest
from unittest.mock import patch

import chess
from fastapi import BackgroundTasks, Response

from profiles import server


class PressureSelection(unittest.TestCase):
    def test_clock_changes_selected_move(self):
        board = chess.Board()
        lines = [([chess.Move.from_uci(move)], score)
                 for move, score in (("e2e4", 0), ("d2d4", -100))]
        req = server.Request(fen=board.fen(), personality="tal", target_elo=2720)
        with (patch.object(server, "MODE", "demo"),
              patch.object(server, "search", return_value=lines),
              patch.object(server.policy, "logits", return_value={"e2e4": -20, "d2d4": 0}),
              patch.object(server.policy, "opening", return_value=None),
              patch.dict("os.environ", MOVE_KEY="")):
            server.policy.logits.cache_info.return_value.hits = 0
            for ms, expected in ((61000, "e2e4"), (29000, "d2d4")):
                req.clock_ms = ms
                result = server.move(req, Response(), BackgroundTasks(), None)
                self.assertEqual(result["uci"], expected)
