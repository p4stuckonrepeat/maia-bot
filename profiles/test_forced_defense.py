"""Separate offline tactical regressions. No model or engine required."""
import unittest

from players.audit_forcing import CASES, position
from . import extension_play as play
from .tal_rapid import avoid_forced_mate


def after(board, move):
    child = board.copy(stack=False)
    assert child.is_legal(move)
    child.push(move)
    return child


def checking_mates(board):
    # Independent of the selector's three-defense cutoff and capture heuristics.
    for move in board.legal_moves:
        if not board.gives_check(move):
            continue
        checked = after(board, move)
        if all(any(after(reply, m).is_checkmate() for m in reply.legal_moves)
               for reply in (after(checked, defense) for defense in checked.legal_moves)):
            yield board.san(move)


class ForcedDefense(unittest.TestCase):
    def test_traps(self):
        for key, check in [('legal', 'Bxf7+'), ('rank', 'Qe1+'), ('smother', 'Qg8+')]:
            source, pair = CASES[key]
            b = position(source)
            moves = [b.parse_san(m) for m in pair.split()]
            state = b.fen(), list(b.move_stack)
            self.assertIn(check, list(checking_mates(after(b, moves[0]))))
            self.assertFalse(list(checking_mates(after(b, moves[1]))))
            for name in ('tal', 'hikaru'):
                for extension in (False, True):
                    out = play.adjust(name, b, moves, [.88, .12], 30., extension=extension)
                    # These lines are independently proven, with supported
                    # escapes. The stronger final check must remove all mass.
                    self.assertEqual(out[0], 0., (name, key, extension))
                    self.assertGreater(out[1], 0.)
                    self.assertEqual((b.fen(), b.move_stack), state)

    def test_escape_and_offer(self):
        b = position(CASES['escape'][0])
        self.assertFalse(list(checking_mates(after(b, b.parse_san('a3')))))
        b = position(CASES['queen_offer'][0])
        self.assertIn('Qg8+', list(checking_mates(b)))
        b = position(CASES['pin_offer'][0])
        b.push_san('Nxe5')
        self.assertIn('Bxf7+', list(checking_mates(after(b, b.parse_san('Bxd1')))))
        self.assertFalse(list(checking_mates(after(b, b.parse_san('dxe5')))))

    def test_no_transfer_to_unexamined_or_unsafe_moves(self):
        w = [.8, .10, .05, .05, 0.]
        dangers = {0: 'mate', 2: 'fork'}
        self.assertIs(avoid_forced_mate(w, dangers, {0, 2, 3}), w)
        out = avoid_forced_mate(w, dangers, {0, 1, 2, 4})
        self.assertEqual(out[2:], w[2:])
        self.assertAlmostEqual(sum(out), sum(w))
        self.assertGreater(out[1], out[0])
