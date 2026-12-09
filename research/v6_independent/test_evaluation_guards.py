"""Small tests of score handling, split restrictions and repeated-board diagnostics."""
import tempfile
import unittest
from pathlib import Path
import chess
from research.v6_independent import consistency, continuation, split_guard
from research.v6_independent.external_guard import info

class GuardTests(unittest.TestCase):
    def test_refuses_unpinned_screen_before_opening_archive(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); bad=root/'reserve.pgn'; bad.write_text('placeholder')
            with self.assertRaisesRegex(ValueError,'only the pinned'):
                split_guard.run(root/'not-opened.zip',bad,root/'out')
            self.assertFalse((root/'out').exists())

    def test_external_rejects_unfinished_game(self):
        import chess.pgn
        g=chess.pgn.Game(headers={'White':'Tal, Mikhail','Black':'Test, B','Result':'*'})
        self.assertIsNone(info(g,strict=True))

    def test_restoring_full_history_preserves_root_and_moves(self):
        b=chess.Board()
        for u in 'g1f3 g8f6 f3g1 f6g8'.split():b.push_uci(u)
        c=consistency.same_history(b)
        self.assertEqual(b.fen(),c.fen())
        self.assertEqual(b.move_stack,c.move_stack)
        self.assertTrue(c.is_repetition(2))

    def test_continuation_censors_unobserved_horizons(self):
        b=chess.Board()
        moves=[chess.Move.from_uci(u) for u in ('g1f3','g8f6','f3g1')]
        tags=continuation.tags(b,moves)
        self.assertEqual(set(tags),{2})
        self.assertFalse(tags[2]["persistent_deficit"])
        self.assertFalse(tags[2]["quiet_delayed_preparation"])
        self.assertEqual(b.fen(),chess.STARTING_FEN)
        s=continuation.summarize([])
        self.assertEqual(s["16"]["eligible"],0)
        self.assertEqual(s["16"]["tags"]["pressure_while_deficit"]["support"],"insufficient")

    def test_disagreement_and_legal_support(self):
        self.assertAlmostEqual(consistency.collision({'a':.75,'b':.25}),.375)
        self.assertAlmostEqual(consistency.tv({'a':.75,'b':.25},{'a':.25,'b':.75}),.50)
        self.assertEqual(consistency.collision({'a':1.,'b':0.}),0)
        with self.assertRaises(ValueError):consistency.tv({'a':1.},{'b':1.})
        with self.assertRaises(ValueError):consistency.collision({'a':.1})

if __name__=='__main__':unittest.main()
