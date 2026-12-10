import json
from pathlib import Path
import unittest


class ModeReferenceTests(unittest.TestCase):
    def test_reference_has_real_mode_denominators_and_source_identity(self):
        r = json.loads(Path('research/v11/event-mode-reference.json').read_text())
        manifest = json.loads(Path('research/v11/experiment-v1/manifest.json').read_text())
        self.assertEqual(r['archive_sha256'], manifest['archive_sha256'])
        self.assertEqual(set(r['profiles']), {'blitz', 'rapid'})
        for mode, data in r['profiles'].items():
            all_moves = data['groups']['all']
            self.assertEqual(all_moves['games'], len(r['games'][mode]))
            self.assertEqual(sum(v['count'] for k, v in all_moves['metrics'].items()
                                 if k.startswith('piece_')), all_moves['moves'])

    def test_reference_does_not_use_qualification_or_development_games(self):
        r = json.loads(Path('research/v11/event-mode-reference.json').read_text())
        forbidden = set()
        for path in ('research/v11/experiment-v1/manifest.json',
                     'research/v11/neural-qualification-v1/manifest.json'):
            forbidden.update(p['game'] for p in json.loads(Path(path).read_text())['fixtures'])
        self.assertFalse(forbidden & set().union(*(set(ids) for ids in r['games'].values())))


if __name__ == '__main__':
    unittest.main()
