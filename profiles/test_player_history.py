"""Regression coverage for board-only practice requests."""
import unittest
from unittest.mock import patch

import chess

from .players import RecentTurns, opening_history


class PlayerHistory(unittest.TestCase):
    def test_premove_opening_requires_exact_replay(self):
        b = chess.Board()
        b.push_san("e4")
        snapshot = chess.Board(b.fen())
        self.assertEqual(opening_history(snapshot).move_stack, b.move_stack)
        self.assertFalse(snapshot.move_stack)
        self.assertIs(opening_history(b), b)
        snapshot.halfmove_clock = 1
        self.assertFalse(opening_history(snapshot).move_stack)
        b.push_san("c5")
        self.assertEqual(opening_history(chess.Board(b.fen())).move_stack, b.move_stack)

    def test_follow_actual_moves_for_both_sides(self):
        cache = RecentTurns()
        for line in ('e4 e5 Nf3 Nc6 Bc4 Bc5 O-O Nf6 d4 exd4 Nxd4 Nxd4',
                     'e4 a6 e5 d5'):
            board = chess.Board()
            for san in line.split() + [None]:
                key = ('client', board.turn)
                seen = cache.observe(key, chess.Board(board.fen()))
                self.assertEqual(seen.move_stack, board.move_stack[-7:])
                self.assertEqual(cache.observe(key, chess.Board(board.fen())).fen(), board.fen())
                if san:
                    board.push_san(san)

    def test_ambiguous_en_passant_starts_fresh(self):
        cache = RecentTurns()
        board = chess.Board()
        for san in ('e4', 'a6', 'e5'):
            board.push_san(san)
        cache.observe(('black',), chess.Board(board.fen()))
        # Both ...d6 exd6 and ...d5 exd6 e.p. give exactly this FEN.
        board.push_san('d5')
        board.push_san('exd6')
        self.assertFalse(cache.observe(('black',), chess.Board(board.fen())).move_stack)

    def test_expired_unrelated_and_invalid_transitions(self):
        cache = RecentTurns()
        board = chess.Board()
        board.push_san('e4')
        board.push_san('e5')
        self.assertEqual(len(cache.observe(('cold',), chess.Board(board.fen())).move_stack), 2)
        cache = RecentTurns()
        with patch('profiles.players.time.monotonic', return_value=0):
            cache.observe(('a',), board.copy())
            cache.observe(('b',), board.copy())
        board.push_san('Nf3')
        board.push_san('Nc6')
        with patch('profiles.players.time.monotonic', return_value=1):
            self.assertFalse(cache.observe(('c',), chess.Board(board.fen())).move_stack)
            wrong = chess.Board(board.fen())
            wrong.halfmove_clock = 4
            self.assertFalse(cache.observe(('a',), wrong).move_stack)
        with patch('profiles.players.time.monotonic', return_value=601):
            self.assertFalse(cache.observe(('b',), chess.Board(board.fen())).move_stack)


class BulletHistory(unittest.TestCase):
    def test_long_history_request_scope_takeback_and_retries(self):
        import os
        from fastapi.testclient import TestClient
        from .dsc_native import create_app
        from .test_dsc_native import Probe, KEY, ENV, BODY

        line = 'e2e4 e7e5 g1f3 b8c6 f1c4 f8c5 e1g1 g8f6 d2d3 e8g8 b1c3 d7d6'.split()

        def request(moves):
            board = chess.Board()
            for uci in moves:
                board.push_uci(uci)
            return BODY | dict(fen=board.fen(), side='w',
                               history=dict(root_fen=chess.STARTING_FEN, moves=moves))

        data = request(line)
        with patch.dict(os.environ, ENV | {'PRACTICE_PLAYERS':'1'}), \
                patch('profiles.dsc_native.Players') as players, TestClient(create_app(Probe())) as client:
            players.return_value.reply.side_effect = lambda req,b,*a: dict(think_time_ms=0, plies=b.ply(),
                                                                          moves=[m.uci() for m in b.move_stack])
            players.return_value.plans.return_value = []
            for moves in (line, line, line[:-2], line[:-2]+['c2c3','d7d6'], []):
                reply = client.post('/move', headers=KEY, json=request(moves))
                self.assertEqual(reply.json()['moves'], moves)
            self.assertEqual(client.post('/premoves', headers=KEY, json=request(line[:-1])).json()['history_plies'], 11)
            end = request(line[:-1]) | dict(plan_depth=3)
            self.assertEqual(client.post('/premoves', headers=KEY, json=end).status_code, 200)
            self.assertEqual(players.return_value.plans.call_args.args[1], 3)
            self.assertEqual(client.post('/premoves', headers=KEY, json=end | dict(plan_depth=4)).status_code, 422)
            self.assertEqual(client.post('/move', headers=KEY, json=data | dict(plan_depth=3)).status_code, 422)
            for change in (dict(personality='tal',target_elo=2720), dict(time_control='rapid'),
                           dict(strength_mode='custom'), dict(fen=request(line[:-2])['fen']),
                           dict(history=dict(root_fen=chess.STARTING_FEN,moves=['a2a3']*601))):
                self.assertEqual(client.post('/move', headers=KEY, json=data | change).status_code,422)
            self.assertEqual(client.post('/move', json=data).status_code,401)


class BulletContention(unittest.TestCase):
    def test_duplicates_join_but_different_positions_are_bounded(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from fastapi import HTTPException
        from .players import BulletRequests
        queue = BulletRequests()
        started = [Event() for _ in range(6)]
        release = Event()

        def run(i):
            started[i].set()
            release.wait(3)
            return i

        with ThreadPoolExecutor(7) as pool:
            jobs = [pool.submit(queue.run, i, lambda i=i: run(i)) for i in range(6)]
            try:
                self.assertTrue(all(e.wait(1) for e in started))
                self.assertTrue(queue.busy.is_set())
                with self.assertRaises(HTTPException) as error:
                    queue.run(7, lambda: 7)
                self.assertEqual(error.exception.status_code, 429)
                duplicate = pool.submit(queue.run, 1, lambda: 99)
                from concurrent.futures import TimeoutError
                with self.assertRaises(TimeoutError):
                    duplicate.result(.1)
            finally:
                release.set()
            self.assertEqual([j.result() for j in jobs], list(range(6)))
            self.assertEqual(duplicate.result(), 1)
        self.assertFalse(queue.busy.is_set())
        self.assertEqual(queue.run(1, lambda: 99), 99)

    def test_error_releases_capacity(self):
        from .players import BulletRequests
        queue = BulletRequests()
        with self.assertRaises(ValueError):
            queue.run(1, lambda: int("invalid"))
        self.assertFalse(queue.busy.is_set())
        self.assertEqual(queue.run(1, lambda: 42), 42)

    @patch.dict("os.environ", {"TOBY_DIR": ""})
    def test_reserve_when_primary_is_busy(self):
        from contextlib import ExitStack
        from pathlib import Path
        import sys
        from .players import Players
        with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "players"), *sys.path]), ExitStack() as stack:
            players = Players(stack)
            board = chess.Board()
            options = dict(practice=True, base=60, clock=40, control="bullet")
            with players.locks["hiraku"]:
                move, info = players.pick("hiraku", board, **options)
                self.assertTrue(info["compact_review"])
                self.assertFalse(info["toby_used"])
                self.assertTrue(board.is_legal(move))
            _, info = players.pick("hiraku", board, **options)
            self.assertFalse(info["compact_review"])
            self.assertFalse(players.bullet.busy.is_set())

    def test_primary_release_wakes_waiter_and_plans_cache_only_complete_work(self):
        from concurrent.futures import ThreadPoolExecutor
        from contextlib import ExitStack
        from pathlib import Path
        from threading import Event
        import sys
        from .players import Players
        with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "players"), *sys.path]), ExitStack() as stack:
            players = Players(stack)
            board = chess.Board()
            waiting = Event()
            original = players.available.wait

            def wait(timeout):
                waiting.set()
                return original(timeout)

            with ThreadPoolExecutor(1) as pool, players.reserve_lock, patch.object(players.available, "wait", wait):
                with players.locks["hiraku"]:
                    future = pool.submit(players.pick, "hiraku", board, practice=True, base=60, clock=40)
                    self.assertTrue(waiting.wait(1))
                with players.available:
                    players.available.notify_all()
                move, info = future.result(timeout=1)
                self.assertFalse(info["compact_review"])
                self.assertTrue(board.is_legal(move))

            with patch("bullet_search.plan_replies") as plan:
                def interrupted(bot, history, should_yield):
                    players.bullet.busy.set()
                    self.assertTrue(should_yield())
                    players.bullet.busy.clear()
                    return []
                plan.side_effect = interrupted
                self.assertEqual(players.plans(board), [])
                plan.side_effect = None
                plan.return_value = [{"move": "e7e5"}]
                players.plans(board)[0]["move"] = "changed"
                self.assertEqual(players.plans(board), [{"move": "e7e5"}])
                self.assertEqual(plan.call_count, 2)
                board.push_san("e4")
                players.plans(board)
                self.assertEqual(plan.call_count, 3)

    def test_chain_cache_isolated_by_depth_and_nested_data(self):
        from contextlib import ExitStack
        from pathlib import Path
        import sys
        from .players import Players
        with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "players"), *sys.path]), ExitStack() as stack:
            players = Players(stack)
            board = chess.Board("k7/2P5/2K5/8/8/8/8/8 b - - 0 52")
            chain = players.plans(board, 3)
            chain[0]["next"].clear()
            self.assertTrue(players.plans(board, 3)[0]["next"])
            self.assertFalse(any("next" in line for line in players.plans(board)))

    @patch.dict("os.environ", {"TOBY_DIR": "fixture"})
    def test_overlapping_bullet_keeps_toby_and_full_review(self):
        from contextlib import ExitStack
        from pathlib import Path
        import sys
        from .players import Players

        with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "players"), *sys.path]), \
                patch("profiles.toby.Toby") as worker, ExitStack() as stack:
            worker.return_value.predict.side_effect = lambda board, moves, *args, **kwargs: [1/len(moves)] * len(moves)
            players = Players(stack)
            board = chess.Board("r1bq1rk1/pp3ppp/2nbpn2/2pp4/2PP4/2NBPN2/PP3PPP/R1BQ1RK1 w - - 0 10")
            with players.locks["hiraku"]:
                move, info = players.pick("hiraku", board, practice=True, base=60, clock=40, control="bullet")
            self.assertTrue(board.is_legal(move))
            self.assertTrue(info["toby_used"])
            self.assertFalse(info["compact_review"])
