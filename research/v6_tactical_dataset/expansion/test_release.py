"""Small checks for expansion-only release and deterministic referee targeting."""
from pathlib import Path
import tempfile
import unittest
from research.v6_tactical_dataset.expansion import release,verify_motifs

class ReleaseTest(unittest.TestCase):
    def test_strict_protected_names(self):
        for p in ('some/qualification/rows.jsonl','some/RESERVE.pgn','/tmp/project/holdout_table.json'):
            with self.assertRaises(ValueError): release.path_allowed(Path(p))
        release.path_allowed(Path('public-development/rows.jsonl'))

    def test_duplicate_ids_rejected(self):
        with self.assertRaisesRegex(ValueError,'duplicate'):
            release.index([{'id':'one'},{'id':'one'}])

    def test_referee_selection_is_bounded_and_loss_aware(self):
        key='zwischenzug_pattern'
        rows=[dict(id=str(n),game_id=str(n),selection_labels=[key],
                   alternatives=[dict(kind='historical'),dict(kind='immediate_recapture')],
                   motif_evidence={},metadata={'source_outcome':('win','draw','loss')[n%3]}) for n in range(12)]
        first=verify_motifs.select(rows,4)[key]
        self.assertEqual(len(first),4)
        self.assertEqual(first,verify_motifs.select(list(reversed(rows)),4)[key])
        self.assertIn(rows[int(first[0])]['metadata']['source_outcome'],('loss',))

if __name__=='__main__':unittest.main()
