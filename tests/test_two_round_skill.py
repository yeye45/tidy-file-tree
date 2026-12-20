"""Exercise the host hand-off using temporary files and synthetic agent responses."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'core'))
import coverage
import decisions
import executor
import progress
import ui


class TwoRoundSkill(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT, prefix='.organizer-test-rounds-')
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / 'disk'
        self.state = self.root / '_organize'
        self.probe = self.state / 'probe'
        self.probe.mkdir(parents=True)
        self.answers = self.base / 'answers.json'
        env = patch.dict(os.environ, LOCALAPPDATA=str(self.base / 'local'),
                         XDG_STATE_HOME=str(self.base / 'local'), PYTHONUTF8='1')
        env.start()
        self.addCleanup(env.stop)
        self.save(self.state / 'policy.json', {'rules': str(PROJECT / 'rules/default.json')})

    @staticmethod
    def save(path, obj):
        path.write_text(json.dumps(obj, ensure_ascii=False), encoding='utf-8')

    def put(self, stage, node, **fields):
        self.save(self.probe / (stage + '_' + node.name + '.json'), dict(path=str(node), **fields))

    def node(self, name, action='whole', **fields):
        folder = self.root / name
        folder.mkdir(parents=True, exist_ok=True)
        self.put('probe', folder, action=action, **fields)
        return folder

    def cli(self, *args, expected=0):
        result = subprocess.run([sys.executable, '-B', str(PROJECT / 'tidy_file_tree.py'),
                                 'decisions', str(self.root), *args], cwd=self.base,
                                capture_output=True, encoding='utf-8')
        self.assertEqual(result.returncode, expected, result.stderr)
        return result.stdout

    def evaluate(self):
        return decisions.evaluate_root(self.root, quiet=True, reuse_existing=True)

    def snapshot(self):
        return progress.collect_snapshot(self.root)

    def board(self):
        return ui.board_for_root(executor.Journal(self.root))

    def rows(self):
        return coverage.check(self.root, self.probe)

    @staticmethod
    def reply(question, mode='keep', **extra):
        return {**{field: question[field] for field in (*decisions.ANSWER_ID_FIELDS, 'unitIds')},
                'mode': mode, 'hypothesis': 'example', 'verification': dict(method='inspect', findings='ok'),
                'confirmation': dict(holds=True, confidence='high'), **extra}

    def test_new_flow_needs_no_group_files_or_model_calls(self):
        inbox = self.node('Inbox', 'split', actual={'what': 'project drafts'})
        (inbox / 'x.pdf').touch()
        self.put('units', inbox, schema=2, total_units=1, confirmed_units=[
            dict(path='x.pdf', type='document', verified_by='verified here')])
        self.node('Archive', actual={'what': 'archive'})
        loose = self.root / 'loose.md'
        loose.touch()
        self.put('probe', loose, action='whole')
        self.assertTrue(all(row['status'] == 'ok' for row in self.rows()))
        packet = json.loads(self.cli('--round-two', '--fresh'))
        self.assertEqual(len(packet['units']), 3)
        self.assertEqual(len(packet['questions']), 3)
        self.assertIn('verified here', json.dumps(packet))
        self.assertFalse((self.state / 'decisions.json').exists())
        self.save(self.answers, [self.reply(q, planningGroup='Work', relation='theme')
                                 for q in packet['questions']])
        self.cli('--fresh', '--answers', self.answers)
        saved = json.loads(self.cli('--round-two'))
        self.assertEqual({q['status'] for q in saved['questions']}, {'confirmed'})
        self.assertEqual({q['aiJudgement']['planningGroup'] for q in saved['questions']}, {'Work'})
        self.assertEqual(self.snapshot()['nextStep']['id'], 'no_changes')
        self.assertEqual(self.board()['matchedAnswers'], 3)
        snap = self.snapshot()
        self.assertEqual(snap['rounds']['units'], 3)
        self.assertEqual(snap['rounds']['whole'], 2)
        self.assertEqual(snap['rounds']['verified'], 3)
        self.assertTrue(all(g['batchEligible'] for n in self.board()['nodes'] for g in n['groups']))
        row = next(n for n in snap['nodes'] if n['name'] == 'Inbox')
        self.assertEqual((row['unitCount'], row['groupCount'], row['statuses']), (1, 1, ['verified']))
        fresh = json.loads(self.cli('--round-two', '--fresh'))
        self.assertEqual({q['status'] for q in fresh['questions']}, {'pending'})
        (self.root / 'new.xlsx').touch()
        self.assertNotEqual(self.snapshot()['nextStep']['id'], 'no_changes')

    def test_rules_cannot_suppress_placement_or_stale_evidence(self):
        inbox = self.node('Inbox', 'split', actual=dict(what='class'))
        (self.root / '学习资料').mkdir()
        (inbox / 'lesson.pdf').touch()
        self.put('units', inbox, total_units=1, confirmed_units=[dict(path='lesson.pdf', type='course')])
        self.put('group', inbox, groups=[dict(name='Python课程', units=['lesson.pdf'])])
        data = self.evaluate()
        q, = data['aiQuestions']
        self.assertEqual(q['suggestion']['mode'], 'move')
        self.assertEqual(data['summary']['needCheck'], 1)
        self.assertTrue(self.board()['nodes'][0]['groups'][0]['suggest']['needsCheck'])
        self.save(self.answers, [self.reply(q)])
        decisions.apply_answers(data['nodes'], self.answers, data['zones'], root=self.root)
        self.save(self.state / 'decisions.json', data)
        self.assertEqual(self.board()['matchedAnswers'], 1)
        self.put('units', inbox, total_units=1, confirmed_units=[dict(path='lesson.pdf', type='client')])
        changed = self.evaluate()['aiQuestions'][0]
        self.assertEqual(changed['unitIds'], q['unitIds'])
        self.assertEqual(changed['status'], 'stale')
        self.assertEqual(self.board()['matchedAnswers'], 0)
        self.put('probe', inbox, action='split', actual=dict(what='client project'))
        self.assertNotEqual(changed['observationId'], self.evaluate()['aiQuestions'][0]['observationId'])

    def test_same_answer_id_is_order_independent(self):
        self.node('One')
        (self.root / 'Archive').mkdir()
        q = self.evaluate()['aiQuestions'][0]
        a, b = self.reply(q), self.reply(q, mode='move', target='Archive')
        conflicts = []
        for replies in ([a, b], [b, a], [a, a]):
            data = self.evaluate()
            self.save(self.answers, replies)
            counts = decisions.apply_answers(data['nodes'], self.answers, data['zones'], root=self.root)
            group = data['nodes'][0]['groups'][0]
            if replies[0] != replies[1]:
                self.assertEqual(counts, (0, 2))
                self.assertTrue(group['suggest']['needsCheck'])
                conflicts.append(group['conflictingAnswers'])
            else:
                self.assertEqual(counts, (1, 0))
        self.assertEqual(*conflicts)

    def test_conflict_requires_an_explicit_resolution(self):
        self.node('One')
        q, = self.evaluate()['aiQuestions']
        a, b = self.reply(q), self.reply(q, mode='uncertain')
        self.save(self.answers, [a, b])
        self.cli('--answers', self.answers, expected=1)
        packet = json.loads(self.cli('--round-two', expected=1))
        self.assertEqual(len(packet['conflicts'][0]['answers']), 2)
        group = self.board()['nodes'][0]['groups'][0]
        self.assertEqual(group['status'], 'conflict')
        self.assertIsNone(group['suggest']['target'])
        self.assertFalse(group['batchEligible'])
        self.assertNotIn('conflictingAnswers', group)
        self.assertEqual(self.snapshot()['rounds']['conflict'], 1)
        self.assertFalse(self.snapshot()['stages']['s6']['ok'])
        self.save(self.answers, [a])
        self.cli('--answers', self.answers)
        self.assertEqual(json.loads(self.cli('--round-two'))['conflicts'], [])

    def test_pending_changes_when_the_file_or_policy_changes(self):
        item = self.root / 'item.txt'
        item.touch()
        self.put('probe', item, action='whole')
        for path in [item, self.state / 'policy.json']:
            q, = self.evaluate()['aiQuestions']
            self.save(self.answers, [self.reply(q)])
            self.cli('--answers', self.answers)
            self.assertTrue(self.snapshot()['stages']['s6']['ok'])
            self.assertTrue(self.board()['nodes'][0]['groups'][0]['batchEligible'])
            self.save(path, dict(setup=dict(goal='review')))
            changed = self.board()['nodes'][0]['groups'][0]
            self.assertFalse(changed['batchEligible'])
            self.assertEqual(changed['status'], 'stale')
            self.assertFalse(self.snapshot()['stages']['s6']['ok'])
            self.assertNotEqual(self.snapshot()['nextStep']['id'], 'no_changes')

    def test_duplicate_shards_quarantined_everywhere(self):
        node = self.node('One', 'split')
        (node / 'a').touch()
        self.put('units', node, total_units=1, loose_files_as_units=['a'])
        for name in ('group', 'group_other'):
            self.put(name, node, groups=[dict(name=name, units=['a'])])
        self.assertTrue(self.evaluate()['conflicts'])
        self.assertFalse(self.board()['nodes'])
        self.assertFalse(self.snapshot()['stages']['s6']['ok'])
        self.assertTrue(any(r['status'] == 'ERROR' for r in self.rows()))
        self.assertBlocked(node / 'a')

    def test_global_assignment_preserves_both_sources_by_id_or_absolute_path(self):
        first, second = [self.node(name, 'split') for name in ('Left', 'Right')]
        for folder in first, second:
            (folder / 'x.txt').touch()
            self.put('units', folder, total_units=1, loose_files_as_units=['x.txt'])
        ids = list(self.evaluate()['units'])
        for members in ([dict(unitId=i) for i in ids], ['x.txt', str(second / 'x.txt')]):
            self.put('group', first, groups=[dict(name='Both', units=members)])
            self.put('group', second, groups=[])
            self.assertEqual([r['status'] for r in self.rows()], ['ok', 'ok'])
            group = self.board()['nodes'][0]['groups'][0]
            self.assertEqual(set(group['unitIds']), set(ids))
            self.assertEqual({u['relative'] for u in group['units']}, {'Left/x.txt', 'Right/x.txt'})
            snap = self.snapshot()
            self.assertEqual((snap['rounds']['units'], snap['rounds']['groups']), (2, 1))
            self.assertEqual([row['groupCount'] for row in snap['nodes']], [1, 1])
            self.assertEqual({u['source'] for u in group['units']},
                             {str(folder / 'x.txt') for folder in (first, second)})

    def assertBlocked(self, path):
        for review in (True, False):
            ready, blocked = executor.preflight(self.root, [dict(op='rename', src=str(path), dst='x2')], review=review)
            self.assertFalse(ready)
            self.assertEqual(len(blocked), 1)
        with self.assertRaises(executor.SafetyError):
            progress._submit_workbench(executor.Journal(self.root), [['rename', str(path), 'x2', 'test']])

    def test_boundaries_cover_components_and_whole_directories(self):
        folder = self.node('Inbox', 'split')
        parts = ['a.part1.rar', 'a.part2.rar']
        for name in parts:
            (folder / name).touch()
        self.put('units', folder, schema=2, total_units=1, confirmed_units=[dict(path=parts[0], members=parts)])
        self.assertEqual(self.rows()[0]['status'], 'ok')
        self.assertEqual(len(self.evaluate()['units']), 1)
        self.assertBlocked(folder / parts[1])
        self.put('units', folder, total_units=2, loose_files_as_units=parts)
        self.put('group', folder, groups=[dict(name='archive', units=parts, keep_together=True)])
        self.assertBlocked(folder / parts[0])
        bundle = self.node('Bundle')
        (bundle / 'readme').touch()
        self.assertBlocked(bundle / 'readme')
        ready, blocked = executor.preflight(bundle, [
            dict(op='rename', src=str(bundle / 'readme'), dst='new.txt')])
        self.assertFalse(ready)
        self.assertEqual(len(blocked), 1)
        legacy = self.base / 'legacy.tsv'
        fields = ('path', 'hypothesis', 'evidence', 'verdict', 'confidence', 'target', 'note')
        legacy.write_bytes(executor.encode_tsv([dict(zip(fields, (str(bundle), 'x', 'x', 'merge',
                                            'high', str(folder), 'x')))], fields))
        actions = executor.read_actions(SimpleNamespace(root=self.root, plan=legacy, rename=None, actions=None))
        self.assertEqual([a['src'] for a in actions], [str(bundle)])

    def test_undeclared_children_and_uncertain_units_remain_pending(self):
        parent = self.node('Inbox', 'enter', enter_children=['Known'])
        self.node('Inbox/Known')
        (parent / 'unknown').mkdir()
        (parent / 'loose.txt').touch()
        self.assertEqual(sum(r['status'] == 'MISSING' for r in self.rows()), 2)
        self.assertEqual(self.snapshot()['stages']['s1']['done'], 2)
        self.put('probe', parent, action='split')
        (parent / 'unknown' / 'x').touch()
        self.put('units', parent, total_units=0, sub_containers=['unknown', 'Known'],
                 uncertain=[dict(path='loose.txt', reason='needs inspection')])
        self.assertTrue(any(r['node'].endswith('unknown') and r['status'] == 'MISSING' for r in self.rows()))
        self.assertIn('needs inspection', json.dumps(self.evaluate()['aiQuestions']))
        self.assertFalse(self.snapshot()['stages']['s6']['scopeComplete'])
        self.assertBlocked(parent / 'loose.txt')

    def test_exact_destination_is_guarded_and_reusable(self):
        self.node('Item')
        deep = self.root / 'A/B/C/Deep'
        deep.mkdir(parents=True)
        data = self.evaluate()
        q = data['aiQuestions'][0]
        self.save(self.answers, [self.reply(q, mode='move', target=str(deep))])
        decisions.apply_answers(data['nodes'], self.answers, data['zones'], root=self.root)
        self.save(self.state / 'decisions.json', data)
        self.assertEqual(self.evaluate()['aiQuestions'][0]['status'], 'confirmed')
        self.assertEqual(self.board()['nodes'][0]['groups'][0]['suggest']['target'], str(deep))
        self.save(self.state / 'policy.json', dict(no_go_zones=['A/B']))
        for bad in (deep, self.base, self.state):
            self.assertIsNone(decisions.exact_zone(str(bad), self.root))
        self.assertEqual(self.board()['matchedAnswers'], 0)
