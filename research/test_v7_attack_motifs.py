import io
import unittest

import chess
import chess.pgn

from research.v7_attack_motifs import carry_ids, game_rows, zone_units

class LineageTests(unittest.TestCase):
    def play(self,board,ids,*moves):
        for u in moves:
            m=board.parse_san(u)
            carry_ids(board,m,ids)
            board.push(m)
            self.assertEqual(set(ids),set(board.piece_map()))

    def test_en_passant_identity(self):
        b=chess.Board(); ids={sq:sq for sq in b.piece_map()}
        self.play(b,ids,"e4","a6","e5","d5","exd6")
        self.assertEqual(ids[chess.D6],chess.E2)
        self.assertNotIn(chess.D7,ids.values())

    def test_castling_both_piece_identities(self):
        b=chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        ids={sq:sq for sq in b.piece_map()}
        self.play(b,ids,"O-O","O-O-O")
        self.assertEqual((ids[chess.G1],ids[chess.F1]),(chess.E1,chess.H1))
        self.assertEqual((ids[chess.C8],ids[chess.D8]),(chess.E8,chess.A8))

    def test_no_future_label_is_fabricated(self):
        g=chess.pgn.read_game(io.StringIO('[Result "0-1"]\n\n1.f3 e5 2.g4 Qh4# 0-1'))
        v=game_rows(g,chess.BLACK)
        self.assertEqual(4,len(list(g.mainline_moves())))
        self.assertEqual(v[-1]["future_plies"],1)
        self.assertFalse(any(x["persistent"] or x["coherent"] or x["eligible"] for x in v))

    def test_king_not_counted_as_attacking_unit(self):
        b=chess.Board("7k/8/6K1/8/8/8/8/8 w - - 0 1")
        self.assertEqual(zone_units(b,chess.WHITE,{sq:sq for sq in b.piece_map()}),(0.,frozenset()))

if __name__=="__main__":unittest.main()
