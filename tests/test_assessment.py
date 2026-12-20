import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'core'))
from assessment import make_sample, read_sample, read_snapshot, score
from safety import MARKER_FIELDS, SafetyError, encode_tsv


class ClassificationAssessment(unittest.TestCase):
    def test_repeatable_blind_selection_and_scoring(self):
        node = {'path': 'incoming', 'groups': []}
        for index, name in enumerate(('correct', 'wrong', 'missed', 'uncertain', 'blank')):
            mode = 'keep' if name in ('missed', 'uncertain') else 'move'
            node['groups'].append({'id': str(index), 'name': name, 'units': [name + '.txt'],
                                   'suggest': {'mode': mode, 'target': 'docs', 'needsCheck': mode == 'keep'}})
        snapshot = {'root': 'root', 'nodes': [node]}
        sample = make_sample(snapshot, 5, seed=7)
        self.assertEqual(sample, make_sample(snapshot, 5, seed=7))
        for row in sample['rows']:
            self.assertNotIn('suggest', row)
            name = row['group']
            if name != 'blank':
                row.update(expectedMode='uncertain' if name == 'uncertain' else 'move',
                           expectedTarget='other' if name == 'wrong' else 'docs', reviewSeconds=12)
        report = score(snapshot, sample)
        self.assertEqual([report[key] for key in ('correct', 'wrongMove', 'missedMove', 'uncertain', 'unlabeled')],
                         [1, 1, 1, 1, 1])
        self.assertEqual(report['medianReviewSeconds'], 12)
        self.assertEqual(report['evaluated'], 3)
        self.assertAlmostEqual(report['sampleAccuracy'], 1/3)
        self.assertAlmostEqual(report['wrongMoveRate'], 1/3)

    def test_new_mode_scoring_with_and_without_parent_and_path_normalization(self):
        snapshot = {
            'root': 'root',
            'nodes': [{
                'path': 'incoming',
                'groups': [
                    {'id': 'g1', 'name': 'books', 'units': [{'path': 'incoming/a.epub'}],
                     'suggest': {'mode': 'new', 'newParent': '文档', 'newName': '电子书'}},
                    {'id': 'g2', 'name': 'wallpapers', 'units': ['b.png'],
                     'suggest': {'mode': 'new', 'newParent': None, 'newName': '壁纸'}},
                ],
            }],
        }
        sample = make_sample(snapshot, 2, seed=0)
        for row in sample['rows']:
            if row['group'] == 'books':
                row.update(expectedMode='new', expectedTarget='文档\\电子书/', reviewSeconds=5)
            else:
                row.update(expectedMode='new', expectedTarget='壁纸', reviewSeconds=9)
        report = score(snapshot, sample)
        self.assertEqual(report['correct'], 2)
        self.assertEqual(report['disagreements'], [])
        self.assertEqual(report['medianReviewSeconds'], 7)

    def test_validation_rejects_invalid_inputs(self):
        snapshot = {'root': 'root', 'nodes': [{'path': 'incoming', 'groups': [
            {'id': '0', 'name': 'item', 'units': ['a.txt'], 'suggest': {'mode': 'move', 'target': 'docs'}}]}]}
        for bad_count in (0, 501, True, False, 1.5):
            with self.assertRaises(ValueError):
                make_sample(snapshot, bad_count)
        with self.assertRaises(ValueError):
            make_sample(snapshot, 1, seed=True)
        with self.assertRaises(ValueError):
            make_sample({'root': '', 'nodes': []}, 1)
        with self.assertRaises(ValueError):
            make_sample({'root': 'root', 'nodes': [{'path': 'x', 'groups': [{'name': 'no-id'}]}]}, 1)

        sample = make_sample(snapshot, 1, seed=0)
        row_id = sample['rows'][0]['id']
        bad_samples = [
            {'version': 2, 'rows': []},
            {'version': 1, 'rows': ['not-a-dict']},
            {'version': 1, 'rows': [{'expectedMode': 'keep'}]},
            {'version': 1, 'rows': [{'id': row_id, 'expectedMode': 'keep'}, {'id': row_id, 'expectedMode': 'keep'}]},
            {'version': 1, 'rows': [{'id': row_id, 'expectedMode': 'delete'}]},
            {'version': 1, 'rows': [{'id': row_id, 'expectedMode': 'move', 'expectedTarget': ''}]},
            {'version': 1, 'rows': [{'id': row_id, 'expectedMode': 'move', 'expectedTarget': '../escape'}]},
            {'version': 1, 'rows': [{'id': row_id, 'expectedMode': 'move', 'expectedTarget': '/abs/path'}]},
            {'version': 1, 'rows': [{'id': row_id, 'expectedMode': 'keep', 'reviewSeconds': -1}]},
            {'version': 1, 'rows': [{'id': row_id, 'expectedMode': 'keep', 'reviewSeconds': float('nan')}]},
            {'version': 1, 'rows': [{'id': row_id, 'expectedMode': 'keep', 'reviewSeconds': True}]},
        ]
        for bad in bad_samples:
            with self.assertRaises(ValueError, msg=repr(bad)):
                score(snapshot, bad)

    def test_readers_block_protected_and_malformed_files(self):
        with tempfile.TemporaryDirectory(prefix='.organizer-test-', dir=PROJECT) as tmp:
            base = Path(tmp)
            root = base / 'root'
            state = root / '_organize'
            secret_dir = root / 'SecretBox'
            state.mkdir(parents=True)
            secret_dir.mkdir(parents=True)
            secret_file = secret_dir / 'decisions.json'
            secret_file.write_text(json.dumps({'root': str(root), 'nodes': []}), encoding='utf-8')
            markers = [{'path': str(secret_dir), 'kind': 'SECRET', 'by': 'user', 'note': '-', 'ts': '-'}]
            (state / 'markers.tsv').write_bytes(encode_tsv(markers, MARKER_FIELDS))

            env = {'LOCALAPPDATA': str(base / 'local'), 'XDG_STATE_HOME': str(base / 'state')}
            with patch.dict(os.environ, env):
                with self.assertRaises(SafetyError):
                    read_snapshot(secret_file)
                prior = state / 'decisions.json'
                prior.write_text(json.dumps({'root': str(root), 'nodes': [{
                    'path': str(root), 'groups': [
                        {'id': 'hidden', 'name': 'private-group', 'units': [str(secret_file)]},
                        {'id': 'visible', 'name': 'public-group', 'units': ['visible.txt']},
                    ]}]}), encoding='utf-8')
                rows = make_sample(read_snapshot(prior), 10)['rows']
                self.assertEqual([row['group'] for row in rows], ['public-group'])
                bad_sample = root / 'bad_sample.json'
                bad_sample.write_text(json.dumps({'version': 99, 'rows': []}), encoding='utf-8')
                with self.assertRaises(ValueError):
                    read_sample(bad_sample)


if __name__ == '__main__':
    unittest.main()
