import os
from contextlib import ExitStack
from unittest import TestCase
from unittest.mock import patch

import chess
from fastapi import HTTPException

from .players import Players, book_key, repertoire, PLAYERS
from .practice_http import PremoveRequest, TARGETS
from .server_plans import build


def request(board, profile="tal", **options):
    return PremoveRequest(plan_version=5, personality=profile, target_elo=TARGETS[profile],
                          time_control="rapid" if profile == "tal" else "bullet", fen=board.fen(),
                          side="b" if board.turn else "w", **options)


class ServerPlans(TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, {"TOBY_DIR": "fixture"}))
        stack.enter_context(patch("profiles.toby.Toby"))
        self.p = Players(stack)

    def test_book_conflict_and_memory(self):
        b = chess.Board()
        b.push_san("e4")
        expected = b.copy()
        expected.push_san("c5")
        for profile in ("tal", "hiraku"):
            req = request(b, profile, past_openings={book_key(expected): "g1f3"})
            frames = build(self.p, req, b)
            hint, play = frames
            self.assertEqual(hint["kind"], "white")
            self.assertEqual(hint["trigger"], "c7c5")
            self.assertEqual(hint["move"], play["move"])
            self.assertIn(expected.fen(), play["positions"])
            self.assertIn(play["move"], repertoire(self.p.profiles[PLAYERS[profile]], expected)[1])
            self.assertEqual(play["move"] == "g1f3", profile == "tal")
        self.p.toby.predict.assert_not_called()

    def test_race_and_continuity(self):
        b = chess.Board('7k/8/8/8/8/8/P7/7K b - - 0 42')
        move = chess.Move.from_uci("a2a4")
        with patch.object(self.p, "_distribution", return_value=([move],[1.],0)) as model:
            frames = build(self.p, request(b), b)
        self.assertEqual(model.call_count, 1)
        self.assertEqual([f['move'] for f in frames[::2]], "a2a4 a4a5 a5a6 a6a7 a7a8q".split())
        for hint, play in zip(frames[::2], frames[1::2]):
            self.assertEqual((hint["kind"], play["kind"]), ("red", "play"))
            self.assertEqual(hint["move"], play["move"])
            for state in hint["positions"]:
                parent = chess.Board(state)
                for trigger in list(parent.legal_moves):
                    parent.push(trigger)
                    self.assertIn(parent.fen(), play["positions"])
                    self.assertTrue(parent.is_legal(chess.Move.from_uci(play["move"])))
                    parent.pop()

    def test_manual(self):
        b = chess.Board("8/8/3k4/P7/8/8/8/4K3 b - - 0 42")
        moves = "a5a6 a6a7 a7a8q".split()
        with self.assertRaises(HTTPException):
            build(self.p, request(b, plan_mode="queue", plan_moves=moves), b)
        b = chess.Board('7k/8/8/8/8/8/P7/7K b - - 0 42')
        req = request(b, plan_mode="queue", plan_moves="a2a3 a3a4 a4a5 a5a6 a6a7 a7a8n".split())
        self.assertEqual(len(build(self.p, req, b)), 12)
        b = chess.Board()
        req = request(b, plan_mode="line", plan_moves="e2e4 c7c5 g1f3".split())
        req.side = 'w'
        frames = build(self.p, req, b)
        self.assertEqual([f['kind'] for f in frames], ['play','white','play'])
        self.assertEqual(frames[1]['trigger'], 'c7c5')

    def test_live_turn_has_priority_over_speculation(self):
        board = chess.Board()
        board.push_san("e4")
        board.push_san("f6")
        self.p.live_requests = 1
        with self.assertRaises(HTTPException) as busy:
            self.p._distribution('tal', board, speculative=True)
        self.assertEqual(busy.exception.status_code, 429)
        self.p.toby.predict.assert_not_called()
        self.p.live_requests = 0
        self.p.toby.predict.return_value = None
        with self.assertRaises(HTTPException):
            self.p._distribution('tal', board)
        self.assertFalse(self.p.worker.locked())
        self.assertEqual(self.p.live_requests, 0)

    def test_history_recovery_is_scoped_and_validates_board(self):
        from .practice_http import extension_position
        board = chess.Board()
        board.push_san("e4")
        for moves in (["d2d4"], ["e2e5"]):
            req = request(board, history=dict(root_fen=chess.STARTING_FEN, moves=moves))
            with self.assertRaises(HTTPException):
                extension_position(req)
            req.instant_book = True
            recovered, reset = extension_position(req)
            self.assertTrue(reset)
            self.assertEqual(recovered.fen(), board.fen())
            self.assertFalse(recovered.move_stack)
            for fen in ("invalid", chess.Board(None).fen(), "7k/6Q1/6K1/8/8/8/8/8 b - - 0 42"):
                req.fen = fen
                with self.assertRaises(HTTPException):
                    extension_position(req)
        req = request(board, instant_book=True,
                      history=dict(root_fen=chess.STARTING_FEN, moves=["e2e4"]))
        valid, reset = extension_position(req)
        self.assertFalse(reset)
        self.assertEqual(valid.move_stack, board.move_stack)
