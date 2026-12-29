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
            # No exchange, forced reply or pawn race after 6.Nc3.
            players.return_value.prepare.return_value = None
            players.return_value.reply.side_effect = lambda req,b,*a: dict(think_time_ms=0, plies=b.ply(),
                                                                          moves=[m.uci() for m in b.move_stack])
            for moves in (line, line, line[:-2], line[:-2]+['c2c3','d7d6'], []):
                reply = client.post('/move', headers=KEY, json=request(moves))
                self.assertEqual(reply.json()['moves'], moves)
            self.assertEqual(client.post('/premoves', headers=KEY, json=request(line[:-1])).json()['history_plies'], 11)
            end = request(line[:-1]) | dict(plan_depth=3)
            self.assertEqual(client.post('/premoves', headers=KEY, json=end).status_code, 200)
            self.assertEqual(client.post("/premoves", headers=KEY, json=end).json()["lines"], [])
            self.assertEqual(players.return_value.prepare.call_args.args[0].fen(), end["fen"])
            self.assertEqual(client.post('/premoves', headers=KEY, json=end | dict(plan_depth=4)).status_code, 422)
            self.assertEqual(client.post('/move', headers=KEY, json=data | dict(plan_depth=3)).status_code, 422)
            players.return_value.plan_reply.return_value = None
            for profile, rating, mode, base in [('tal', 2720, 'rapid', 600), ('hiraku', 3200, 'bullet', 60)]:
                plan = end | dict(plan_version=4, personality=profile, target_elo=rating, time_control=mode)
                reply = client.post('/premoves', headers=KEY, json=plan)
                self.assertEqual(reply.status_code, 200, reply.text)
                self.assertEqual(reply.json()['plan_version'], 4)
                args = players.return_value.plan_reply.call_args.args
                self.assertEqual((args[0], args[3]), (profile, base))
                for wrong in (dict(side='b'), dict(plan_version=6), dict(strength_mode='custom')):
                    self.assertEqual(client.post('/premoves', headers=KEY, json=plan | wrong).status_code, 422)
            tal = data | dict(personality="tal", target_elo=2720, time_control="rapid")
            self.assertEqual(client.post('/move', headers=KEY, json=tal).json()["plies"], len(line))
            for requested, control in ((None, 'rapid'), ('rapid', 'rapid'), ('bullet', 'bullet')):
                body = tal | dict(mode="raw", time_control=requested)
                self.assertEqual(client.post('/move', headers=KEY, json=body).status_code, 200)
                self.assertEqual(players.return_value.reply.call_args.args[-1], control)
            for change in (dict(strength_mode='custom'), dict(fen=request(line[:-2])['fen']),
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
