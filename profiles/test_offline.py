"""Tests against an actual local Stockfish process (not a mocked evaluator)."""
import os
import unittest

import chess

from .offline import OfflineProfiles, StockfishReview, stockfish_path


class ProfilePolicy:
    def __init__(self):
        self.seen = []

    def logits(self, profile, fen):
        self.seen.append(profile)
        board = chess.Board(fen)
        favorite = ({"tal": "e2e4", "hiraku": "d2d4"} if board.turn else
                    {"tal": "b8c6", "hiraku": "g8f6"})[profile]
        return {move.uci(): (-.1 if move.uci() == favorite else -5.)
                for move in board.legal_moves}


@unittest.skipUnless(stockfish_path(), "set STOCKFISH for real UCI integration")
class OfflineIntegration(unittest.TestCase):
    def test_both_profiles_use_one_batched_stockfish_review(self):
        class ObservedStockfish(StockfishReview):
            def __init__(self, path):
                super().__init__(path)
                self.requests = []

            def review(self, board, ms, roots=None):
                self.requests.append((ms, roots))
                return super().review(board, ms, roots)

        engine = ObservedStockfish(stockfish_path())
        self.addCleanup(engine.close)
        policy = ProfilePolicy()
        board = chess.Board()
        with OfflineProfiles(policy=policy, engine=engine, root_count=4,
                             reference_ms=90, candidate_ms=200) as runner:
            for profile, favorite in (("tal", "e2e4"), ("hiraku", "d2d4")):
                engine.requests.clear()
                result = runner.pick(board, profile)
                self.assertEqual(result.raw_move.uci(), favorite)
                self.assertIn(result.choice.move, board.legal_moves)
                self.assertEqual(result.search_calls, 2)
                self.assertEqual(engine.requests[0], (90, None))
                budget, roots = engine.requests[1]
                self.assertEqual(budget, 200)
                self.assertEqual(set(roots), set(result.shortlist) | {result.reference_move})
                self.assertLessEqual(len(roots), 5)
                self.assertEqual(len(engine.requests), 2)
                self.assertEqual(result.reviewed_roots, len(roots))
                self.assertGreater(result.choice.safe_count, 0)
                self.assertEqual(result.choice.source, "maia")
        self.assertEqual(policy.seen, ["tal", "hiraku"])
        self.assertEqual(board.fen(), chess.STARTING_FEN)

    def test_real_engine_mate_guard_is_not_labeled_maia(self):
        board = chess.Board()
        for uci in ("f2f3", "e7e5", "g2g4"):
            board.push_uci(uci)
        with OfflineProfiles(policy=ProfilePolicy(), root_count=1,
                             reference_ms=90, candidate_ms=200) as runner:
            for profile in ("tal", "hiraku"):
                result = runner.pick(board, profile)
                self.assertNotEqual(result.raw_move.uci(), "d8h4")
                self.assertEqual(result.choice.move.uci(), "d8h4")
                self.assertEqual(result.choice.source, "engine_guard")
                self.assertEqual(result.search_calls, 2)
        self.assertEqual(len(board.move_stack), 3)

    @unittest.skipUnless(os.environ.get("REAL_MODELS") == "1",
                         "requires both packed Maia checkpoints and torch")
    def test_real_profile_models_each_do_a_legal_non_book_selection(self):
        board = chess.Board("7k/8/8/8/4P3/8/1K6/8 w - - 0 1")
        with OfflineProfiles(reference_ms=90, candidate_ms=200) as runner:
            for profile in ("tal", "hiraku"):
                self.assertIsNone(runner.policy.opening(profile, board.fen()))
                result = runner.pick(board, profile)
                self.assertIn(result.choice.move, board.legal_moves)
                self.assertLessEqual(result.search_calls, 2)
                self.assertIn(profile, runner.policy.verified)
            self.assertEqual(set(runner.policy.engines), {"tal", "hiraku"})
