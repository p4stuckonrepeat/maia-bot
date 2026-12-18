"""Synthetic tests for the audit; no model, engine, or outside corpus required."""
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest

import chess

from profiles.audit import audit, exclusions, name_key, panel, summarize


class OfflineAudit(unittest.TestCase):
    def test_completed_pgn_names_and_exclusion(self):
        pgn = ('[White "Tal, Mikhail"]\n[Black "Opponent"]\n[Result "1-0"]\n\n'
               '1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 1-0\n')
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'reference.pgn'
            path.write_text(pgn, encoding='utf-8')
            args = (3, 0, 3, 2)
            used_games, used_positions = set(), set()
            self.assertEqual(name_key('Mikhail Tal'), name_key('Tal, Mikhail'))
            accepted = panel(path, ('Mikhail Tal',), used_games, used_positions, *args)
            self.assertEqual(len(accepted), 2)
            self.assertEqual(len(used_games), 1)
            self.assertEqual(panel(path, ('Mikhail Tal',), used_games, used_positions, *args), [])
            self.assertEqual(panel(path, ('Mikhail Tal',), *exclusions([path]), *args), [])

    def test_counts_only_legitimate_paired_comparisons(self):
        e4, d4 = (chess.Move.from_uci(m) for m in ('e2e4', 'd2d4'))

        class Fake:
            faulty = False

            def pick(self, board, profile, *, rng):
                move = e4 if profile == 'tal' else chess.Move.null() if self.faulty else d4
                choice = SimpleNamespace(move=move, source='maia', delta_cp=0)
                return SimpleNamespace(choice=choice, raw_move=e4, shortlist=(e4, d4),
                                       elapsed_ms=12.)

        sample = [(chess.STARTING_FEN, e4, 'game', 0, 'other')]
        picker = Fake()
        info = summarize(list(audit(picker, 'tal', sample, 9)), 'tal', 9)
        self.assertEqual(info['paired']['own_minus_other_game_weighted_match_rate'], 1.)
        self.assertEqual(info['paired']['different_raw_maia'], 0)
        picker.faulty = True
        info = summarize(list(audit(picker, 'tal', sample, 9)), 'tal', 9)
        self.assertEqual(info['paired']['both_succeeded'], 0)
        self.assertIsNone(info['paired']['own_minus_other_game_weighted_match_rate'])
        self.assertEqual(info['per_profile']['hiraku']['errors'], 1)


class AuditBackend(unittest.TestCase):
    def test_maia_default_does_not_import_engine_backend(self):
        import sys
        from unittest.mock import patch
        from profiles.audit import make_picker
        from profiles.practice import PracticeProfiles

        with patch.dict(sys.modules, {"profiles.offline": None}):
            self.assertIsInstance(make_picker("maia-only"), PracticeProfiles)
