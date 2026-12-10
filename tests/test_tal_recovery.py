import unittest
from unittest.mock import patch
import chess
from bot.tal_recovery import TalSearch, safety

class Recovery(unittest.TestCase):
    def test_mate_veto_and_input_history(self):
        b=chess.Board(); b.push_uci('f2f3');b.push_uci('e7e5')
        original=b.fen(),list(b.move_stack)
        selected=chess.Move.from_uci('g2g4'); alternative=chess.Move.from_uci('g2g3')
        m,n=safety(b,selected,[{'move':alternative}],{'soft_seconds':1})
        self.assertEqual(m,alternative);self.assertIn('mate_in_one',n)
        self.assertEqual((b.fen(),b.move_stack),original)

    def test_unrecapturable_queen_is_vetoed(self):
        b=chess.Board('1k6/8/8/8/4p3/8/8/3Q2K1 w - - 0 1')
        m,n=safety(b,chess.Move.from_uci('d1d3'),[{'move':chess.Move.from_uci('d1e2')}],{'soft_seconds':1})
        self.assertEqual(m.uci(),'d1e2');self.assertIn('unrecapturable',n)

    def test_quiet_position_and_budget(self):
        b=chess.Board();m=chess.Move.from_uci('e2e4')
        self.assertEqual(safety(b,m,[],{'soft_seconds':1})[0],m)
        self.assertEqual(safety(b,m,[],{'max_nodes':0})[0],m)

    def test_existing_two_ply_search_uses_native_value_to_reject_top_prior(self):
        s=TalSearch(None); b=chess.Board()
        def top(board,*args):
            if not board.move_stack:
                return [{'move':chess.Move.from_uci(u),'policy':p,'wdl':(500,0,500)}
                        for u,p in [('e2e4',.7),('d2d4',.3)]]
            win=900 if board.move_stack[0].uci()=='e2e4' else 100
            return [{'move':next(iter(board.legal_moves)), 'policy':1.,'wdl':(win,0,1000-win)}]
        with patch('bot.search.Search._top',side_effect=top):
            move,_,_=s.choose(b,{'elo':2200,'temperature':.6},{'max_calls':4,'soft_seconds':1,'depth':1})
        self.assertEqual(move.uci(),'d2d4'); self.assertEqual(s.calls,3)
        self.assertEqual(b.fen(),chess.STARTING_FEN)

    def test_search_budget_restores_board_after_interrupted_recursion(self):
        s=TalSearch(None);b=chess.Board();original=b.fen()
        def top(board,*args):
            return [{'move':next(iter(board.legal_moves)), 'policy':.5,'wdl':(500,0,500)}]
        with patch('bot.search.Search._top',side_effect=top):
            move,_,note=s.choose(b,{'elo':2200,'temperature':.6},{'max_calls':1,'soft_seconds':1,'depth':1})
        self.assertIsNone(move);self.assertIn('budget',note);self.assertEqual(b.fen(),original)
