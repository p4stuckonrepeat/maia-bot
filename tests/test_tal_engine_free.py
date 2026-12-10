"""Fixed-position control of engine-removal boundaries; no neural inference."""
import ast
import copy
from pathlib import Path
import random
import unittest
import yaml
import chess

ROOT = Path(__file__).resolve().parents[1]

class Isolation(unittest.TestCase):
    def test_only_external_engine_configuration_changed(self):
        old = yaml.safe_load((ROOT/'tests/fixtures/tal-before-engine-removal.yml').read_text())
        new = yaml.safe_load((ROOT/'tests/fixtures/tal-engine-free-baseline.yml').read_text())
        self.assertTrue(new.pop('engine_free'))
        for name in ('tal_rules2', 'brilliant', 'guard'):
            self.assertTrue(old[name]['enabled'])
            self.assertFalse(new[name]['enabled'])
            new[name]['enabled'] = True
        self.assertEqual(old, new)  # includes model, sampling, timing and search

    def test_fixed_positions_use_identical_pre_filter_selection(self):
        # Execute the actual pick_move method with recorded-policy-style test
        # doubles. No maia/torch import, checkpoint load or engine executable.
        tree = ast.parse((ROOT/'bot/main.py').read_text())
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Bot')
        method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == 'pick_move')
        ns = {'chess': chess, 'random': random}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])), 'pick_move', 'exec'), ns)
        old = yaml.safe_load((ROOT/'tests/fixtures/tal-before-engine-removal.yml').read_text())
        new = yaml.safe_load((ROOT/'tests/fixtures/tal-engine-free-baseline.yml').read_text())
        class Book:
            def pick(self, *args): return None, None
        class Net:
            def choose(self, board, *args, **kw):
                moves = sorted(board.legal_moves, key=lambda m: m.uci())
                return random.choice(moves), [{'move': m, 'policy': 1/len(moves)} for m in moves], 0.
            choose_styled = choose
        class Filters:
            def __init__(self): self.calls = []
            def tal_rules(self, board, cands, cfg):
                self.calls.append('tal_rules2'); return cands[-1]['move'], None
            def brilliant(self, board, move, top, cfg):
                self.calls.append('brilliant'); return move, None
            def check(self, board, move, cfg, candidates):
                self.calls.append('guard'); return move, None
        class Subject: pass
        positions = [chess.STARTING_FEN, '3B4/5p2/1p1Rp1p1/k7/P7/1P4P1/1P5r/1KR5 b - - 2 40',
                     'r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3']
        for fen in positions:
            for seed in range(20):
                outputs = []
                for cfg, guard in ((new, Filters()), (old, None), (old, Filters())):
                    obj = Subject(); obj.cfg = cfg; obj.book = Book(); obj.maia = Net(); obj.guard = guard
                    random.seed(seed)
                    outputs.append(ns['pick_move'](obj, 'fixture', chess.Board(fen), {'wtime':120000,'btime':120000}, chess.Board(fen).turn, 2200)[0])
                    if cfg is new: self.assertEqual(guard.calls, [])
                self.assertEqual(outputs[0], outputs[1])
                # Any difference versus old is after the identical model choice,
                # in explicitly enabled external-engine stages.
                self.assertIn(outputs[2], chess.Board(fen).legal_moves)

if __name__ == '__main__': unittest.main()
