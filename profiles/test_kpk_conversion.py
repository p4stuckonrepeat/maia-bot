"""Private practice safeguards; no live games or external adjudication."""
import unittest
import chess
from profiles.extension_play import preserve_kpk_conversion

FIXTURE = '5K2/8/4Pk2/8/8/8/8/8 w - - 0 51'

class KPKConversion(unittest.TestCase):
    def test_pawn_push_over_draw(self):
        for board in (chess.Board(FIXTURE), chess.Board(FIXTURE).mirror()):
            moves=list(board.legal_moves)
            weights=[3. if board.piece_type_at(m.from_square)==chess.PAWN else 1. for m in moves]
            original=board.fen()
            actual=preserve_kpk_conversion(board,moves,weights)
            self.assertEqual(actual,[w if board.piece_type_at(m.from_square)==chess.PAWN else 0. for m,w in zip(moves,weights)])
            self.assertEqual(board.fen(),original)

    def test_does_not_invent_support(self):
        board=chess.Board(FIXTURE)
        moves=list(board.legal_moves)
        weights=[0. if board.piece_type_at(m.from_square)==chess.PAWN else 1. for m in moves]
        self.assertEqual(preserve_kpk_conversion(board,moves,weights),weights)

    def test_out_of_scope(self):
        fixtures=['8/8/8/8/8/6k1/R6p/4K3 w - - 0 51', chess.STARTING_FEN,
                  '5K2/4P3/5k2/8/8/8/8/8 w - - 0 51',
                  '5K2/8/4Pk2/8/8/8/8/8 w - - 25 51',
                  '8/8/8/8/8/8/4k2P/6K1 b - - 0 51']
        for fen in fixtures:
            board=chess.Board(fen)
            self.assertTrue(board.is_valid())
            moves=list(board.legal_moves)
            weights=[1.]*len(moves)
            self.assertEqual(preserve_kpk_conversion(board,moves,weights),weights,fen)
