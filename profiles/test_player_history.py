"""Regression coverage for board-only practice requests."""
import unittest
from unittest.mock import patch

import chess

from .players import RecentTurns


class PlayerHistory(unittest.TestCase):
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
