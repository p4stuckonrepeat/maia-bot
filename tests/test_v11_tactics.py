import unittest

import chess

from tal.v11_tactics import Budget, ProofBudget, guard, mate_one, mate_two_after, forced_mate_two, pushed


class TacticalTests(unittest.TestCase):
    def test_no_proven_tactic_leaves_native_preferences_unchanged(self):
        b = chess.Board()
        p = {m.uci(): 1/b.legal_moves.count() for m in b.legal_moves}
        q, proof = guard(b, p, 'rapid')
        self.assertEqual(q, p)
        self.assertFalse(proof['changed_move'])

    def test_counterattack_proof_accounts_for_every_legal_defense(self):
        b = chess.Board('k7/8/2K5/8/8/8/8/5Q2 w - - 0 1')
        original = b.fen(), list(b.move_stack)
        proof = forced_mate_two(b, Budget(10000, 1.))
        self.assertEqual(proof['attacking_moves'], 2)
        child = pushed(b, chess.Move.from_uci(proof['first']))
        self.assertEqual({r['opponent'] for r in proof['defenses']}, {m.uci() for m in child.legal_moves})
        for r in proof['defenses']:
            after = pushed(child, chess.Move.from_uci(r['opponent']))
            self.assertTrue(pushed(after, chess.Move.from_uci(r['mate'])).is_checkmate())
        self.assertEqual((b.fen(), b.move_stack), original)

    def test_counterattack_budget_exhaustion_cannot_return_a_partial_proof(self):
        with self.assertRaises(ProofBudget):
            forced_mate_two(chess.Board(), Budget(0, 1.))

    def test_forced_mate_in_two_checks_every_defender_reply(self):
        b = chess.Board('k7/8/2K5/8/8/8/8/5Q2 w - - 0 1')
        self.assertIsNone(mate_one(b, Budget(1000, 1.)))
        child = pushed(b, chess.Move.from_uci('f1a6'))
        proof = mate_two_after(child, Budget(1000, 1.))
        self.assertEqual({r['opponent'] for r in proof}, {m.uci() for m in child.legal_moves})
        for r in proof:
            after = pushed(child, chess.Move.from_uci(r['opponent']))
            self.assertTrue(pushed(after, chess.Move.from_uci(r['mate'])).is_checkmate())
        child.halfmove_clock = 100
        self.assertTrue(child.can_claim_draw())
        self.assertIsNone(mate_two_after(child, Budget(1000, 1.)))

    def test_detects_actual_counter_mate_and_preserves_input(self):
        b = chess.Board()
        for u in ('f2f3', 'e7e5'):
            b.push_uci(u)
        before = b.fen(), list(b.move_stack)
        p = {m.uci(): 0. for m in b.legal_moves}
        p.update(g2g4=.7, g2g3=.3)
        q, proof = guard(b, p, 'classical')
        self.assertEqual(proof['refuted_by_mate_in_one']['g2g4'], 'd8h4')
        self.assertEqual(q['g2g4'], 0.)
        self.assertEqual(q['g2g3'], 1.)
        self.assertEqual((b.fen(), b.move_stack), before)

    def test_incomplete_proof_never_pretends_to_be_a_mate(self):
        b = chess.Board()
        with self.assertRaises(ProofBudget):
            mate_two_after(b, Budget(0, 1.))

    def test_terminal_draw_has_no_mating_continuation(self):
        b = chess.Board('7k/8/5KQ1/8/8/8/8/8 b - - 0 1')
        self.assertTrue(b.is_stalemate())
        self.assertIsNone(mate_one(b, Budget(100, 1.)))
        self.assertIsNone(mate_two_after(b, Budget(100, 1.)))

    def test_proven_mate_is_legal_and_wins(self):
        b = chess.Board()
        for u in ('f2f3', 'e7e5', 'g2g4'):
            b.push_uci(u)
        u = mate_one(b, Budget(100, 1.))
        self.assertEqual(u, 'd8h4')
        self.assertTrue(pushed(b, chess.Move.from_uci(u)).is_checkmate())


if __name__ == '__main__':
    unittest.main()
