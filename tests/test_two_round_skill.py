"""Exercise the host hand-off using temporary files and synthetic agent responses."""
import json
from itertools import count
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
import safety
import scan_tree
import plan_feedback
import plan_preferences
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

    def test_retired_child_does_not_discard_parent_or_hide_unlisted_sibling(self):
        parent = self.node('Container', 'enter', enter_children=['sdk', 'node_modules'])
        link = parent / 'sdk'
        link.mkdir()
        (parent / 'node_modules').mkdir()
        (parent / 'loose').mkdir()
        self.put('probe', link, action='whole')
        original = safety.is_reparse
        def reparse(path):
            return Path(path) == link or original(path)
        with patch.object(safety, 'is_reparse', reparse):
            rows = self.rows()
            self.assertFalse(any(row['status'] == 'ERROR' for row in rows))
            self.assertEqual({Path(row['node']).name: row['status'] for row in rows
                              if row['status'] != 'stale'}, {'Container': 'ok', 'loose': 'MISSING'})
            self.assertTrue(any(row['status'] == 'stale' for row in rows))
            snap = self.snapshot()
            self.assertFalse(any(Path(row['name']).name in ('sdk', 'node_modules') for row in snap['nodes']))
            self.assertTrue((self.probe / 'probe_sdk.json').exists())

    def test_locked_child_cannot_hide_siblings_or_leak_its_name(self):
        visible = self.node('Visible')
        locked = self.root / 'hidden-lock.tmp'
        locked.touch()
        marker = self.root / 'hidden-secret-name'
        marker.mkdir()
        (self.state / 'markers.tsv').write_bytes(safety.encode_tsv(
            [dict(path=str(marker), kind='SECRET', by='test', note='', ts='')], safety.MARKER_FIELDS))
        def normalize(value):
            if Path(value) == locked:
                raise failure('locked')
            return original(value)
        original = safety._normalize
        for failure in (safety.SafetyError, PermissionError):
            with self.subTest(failure=failure), patch.object(safety, '_normalize', normalize):
                events = list(scan_tree.observations(*scan_tree.scan_protection(self.root), 1))
                self.assertTrue(any(e.get('name') == visible.name for e in events))
                self.assertTrue(any(e.get('id') == 0 and e.get('excluded') == 2 for e in events))
                snapshot = self.snapshot()
                self.assertIn(visible.name, [row['name'] for row in snapshot['nodes']])
                for name in (locked.name, marker.name):
                    self.assertNotIn(name, json.dumps([events, snapshot]))

    def test_preselected_candidates_must_still_pass_witness_guard(self):
        path = self.root / 'hidden.txt'
        path.touch()
        with patch.object(decisions, 'observe_path') as observe:
            self.assertEqual(decisions.observe_sample_files(None, self.root, permit=lambda p: False,
                                                           candidates=[(path.name, str(path))]), [])
            observe.assert_not_called()

    def test_whole_project_samples_match_board_permissions(self):
        node = self.node('Project')
        for path in ['.git/objects/hidden.dat', 'node_modules/pkg/hidden.js', 'src/games/hidden.txt']:
            file = node / path
            file.parent.mkdir(parents=True)
            file.touch()
        if os.name == 'nt':
            (node / 'desktop.ini').touch()
        allowed = node / 'public.md'
        allowed.write_text('visible', encoding='utf-8')
        q, = json.loads(self.cli('--round-two'))['questions']
        self.save(self.answers, [self.reply(q)])
        self.cli('--answers', self.answers)
        group = json.loads((self.state / 'decisions.json').read_text(encoding='utf-8'))['nodes'][0]['groups'][0]
        self.assertEqual({Path(x[0]).name for x in group['observationWitnesses']}, {'Project', 'public.md'})
        self.assertEqual(self.board()['matchedAnswers'], 1)
        self.assertEqual(self.snapshot()['rounds']['verified'], 1)
        allowed.write_text('changed size', encoding='utf-8')
        self.assertEqual(self.snapshot()['rounds']['stale'], 1)
        self.assertEqual(self.board()['matchedAnswers'], 0)

    def test_size_report_counts_visible_files_only_and_preserves_identity(self):
        folder = self.node('Project')
        (folder / 'nested').mkdir()
        (folder / 'nested' / 'notes.txt').write_bytes(b'abc')
        (folder / 'node_modules').mkdir()
        (folder / 'node_modules' / 'ignored.txt').write_bytes(b'abc' * 100)
        board = self.board()
        self.assertNotIn('sizeReport', board)
        measured = ui.board_for_root(executor.Journal(self.root), sizes=True)
        self.assertEqual(measured['planId'], board['planId'])
        group = measured['nodes'][0]['groups'][0]
        self.assertEqual(group['sizeBytes'], 3)
        self.assertTrue(group['sizePartial'])
        ui.measure_groups(measured, executor.Journal(self.root).protection(), seconds=0)
        self.assertIsNone(group['sizeBytes'])
        self.assertTrue(group['sizePartial'])

    def test_space_summary_follows_goal_without_changing_permissions(self):
        self.node('Project')
        for goal, enabled in [('整理归类', False), ('清理腾空间', True), ('先腾空间，再整理归类', True)]:
            self.save(self.state / 'policy.json', dict(setup=dict(goal=goal), allow_cache_cleanup=False))
            board = self.board()
            self.assertEqual(board['spaceGoal'], enabled)
            self.assertEqual(bool(board.get('sizeReport')), enabled)
            self.assertFalse(executor.Journal(self.root).protection().allow_cache_cleanup)

    def test_slow_static_sample_accepts_round_two_answer_and_space_advice(self):
        folder = self.node('Project')
        for i in range(20):
            (folder / f'draft-{i:02}.txt').write_bytes(b'text')
        q, = json.loads(self.cli('--round-two'))['questions']
        self.assertTrue(q['sampleFiles'])
        advice = dict(kind='project', note='Check build settings')
        self.save(self.answers, [self.reply(q, spaceAdvice=advice)])
        # Simulate slow metadata reads without making the test depend on disk speed.
        with patch('time.monotonic', count(0, 0.2).__next__):
            data = self.evaluate()
        self.assertEqual(data['aiQuestions'][0]['observationId'], q['observationId'])
        self.assertEqual(decisions.apply_answers(data['nodes'], self.answers, data['zones']), (1, 0))
        self.save(self.state / 'decisions.json', data)
        with patch('time.monotonic', count(0, 5).__next__):
            board = self.board()
        self.assertEqual(board['matchedAnswers'], 1)
        self.assertEqual(board['nodes'][0]['groups'][0]['ai']['spaceAdvice'], advice)
        (folder / q['sampleFiles'][0]).write_bytes(b'changed evidence')
        self.assertNotEqual(self.evaluate()['aiQuestions'][0]['observationId'], q['observationId'])
        self.assertEqual(self.board()['matchedAnswers'], 0)

    def test_space_advice_never_becomes_an_action(self):
        self.node('Project')
        q, = json.loads(self.cli('--round-two'))['questions']
        advice = dict(kind='project', note='确认可以重建后再用项目工具清理')
        self.save(self.answers, [self.reply(q, spaceAdvice={**advice, 'command': 'ignored', 'target': 'ignored'})])
        self.cli('--answers', self.answers)
        group = self.board()['nodes'][0]['groups'][0]
        self.assertEqual(group['ai']['spaceAdvice'], advice)
        self.assertEqual(group['suggest']['target'], '@keep')
        self.assertEqual(self.snapshot()['nextStep']['id'], 'no_changes')

    def test_round_two_out_utf8_and_resume(self):
        self.node('中文项目')
        out = self.base / 'packet.json'
        self.cli('--round-two', '--out', out)
        packet = json.loads(out.read_bytes().decode('utf-8'))
        self.assertIn('中文项目', out.read_bytes().decode('utf-8'))
        self.assertFalse((self.state / 'decisions.json').exists())
        self.save(self.answers, [self.reply(packet['questions'][0])])
        self.cli('--answers', self.answers)
        self.cli('--round-two', '--out', out)
        self.assertEqual(json.loads(out.read_bytes())['questions'][0]['status'], 'confirmed')
        for existing in (self.answers, self.state / 'decisions.json'):
            before = existing.read_bytes()
            self.cli('--round-two', '--out', existing, expected=2)
            self.assertEqual(existing.read_bytes(), before)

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

    def test_adult_media_can_resume_after_a_deferred_check_without_protection(self):
        choice = '不分开，沿用原分类'
        self.save(self.state / 'policy.json', dict(setup=dict(adult_separation=choice)))
        album = self.node('R18_成人音声', actual=dict(what='音声专辑'))
        (album / '01.wav').touch()
        target = self.root / '音频'
        target.mkdir()
        packet = json.loads(self.cli('--round-two', '--fresh'))
        self.assertEqual(packet['preferences']['setup']['adult_separation'], choice)
        q, = packet['questions']
        self.save(self.answers, [self.reply(q, mode='uncertain',
            verification=dict(method='核对目录结构', findings='本次无法核对音轨内容'),
            confirmation=dict(holds=False, confidence='low'))])
        self.cli('--answers', self.answers)
        self.assertFalse(self.board()['nodes'][0]['groups'][0]['batchEligible'])
        self.assertFalse((self.state / 'markers.tsv').exists())
        self.assertFalse(list(executor.skipped_probes(self.root, self.probe, [])))
        resumed, = json.loads(self.cli('--round-two'))['questions']
        self.assertEqual(resumed['unitIds'], q['unitIds'])
        self.assertNotEqual(resumed['status'], 'confirmed')
        self.save(self.answers, [self.reply(resumed, mode='move', target=str(target),
            verification=dict(method='核对曲目清单和目录结构', findings='音轨属于同一专辑'))])
        self.cli('--answers', self.answers)
        group = self.board()['nodes'][0]['groups'][0]
        self.assertTrue(group['batchEligible'])
        self.assertEqual(group['suggest']['target'], str(target))
        self.assertEqual(self.snapshot()['rounds']['verified'], 1)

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

    def test_shared_question_requires_all_current_user_choices(self):
        for name in ('LoRA', 'AI 模型'):
            self.node(name)
        packet = json.loads(self.cli('--round-two', '--fresh'))
        ids = [q['reviewId'] for q in packet['userDecisions']]
        self.assertEqual(len(ids), 2)
        question = dict(question='模型是否留在配置的位置？', reviewIds=ids)
        self.save(self.answers, dict(answers=[], reviewQuestions=[question]))
        self.cli('--answers', str(self.answers), '--fresh')
        self.cli()
        cards = [g for n in self.board()['nodes'] for g in n['groups']]
        self.assertEqual(len(cards), 2)
        for card in cards:
            self.assertEqual(card['status'], 'user')
            self.assertFalse(card['batchEligible'])
            self.assertEqual(card['reviewQuestion']['question'], question['question'])
        (self.probe / 'probe_LoRA.json').unlink()
        self.assertNotIn(question['question'], json.dumps(self.board(), ensure_ascii=False))
        self.cli('--answers', str(self.answers), '--fresh')
        self.assertNotIn(question['question'], json.dumps(self.board(), ensure_ascii=False))

    def test_feedback_out_is_utf8_scoped_and_only_replaces_the_same_request(self):
        self.node('Guide')
        self.node('Archive')
        self.cli()
        plan = self.state / 'decisions.json'
        original = plan.read_bytes()
        board = self.board()
        card = next(g for n in board['nodes'] for g in n['groups'] if g['name'] == 'Guide')
        reply = dict(version=1, kind='section', scope='文档', groups=[card['feedbackId']], text='保留原名')
        offline = self.base / '反馈.json'
        self.save(offline, reply)
        journal = executor.Journal(self.root)
        token = plan_feedback.save(journal, board, reply)
        scoped = json.loads(self.cli('--feedback', token))
        self.assertEqual([q['group'] for q in scoped['questions']], ['Guide'])
        out = self.base / '局部任务.json'
        for args in [('--feedback', token), ('--round-two', '--feedback', offline)]:
            self.assertEqual(self.cli(*args, '--out', out), '')
            raw = out.read_bytes().decode('utf-8')
            self.assertIn(reply['text'], raw)
            self.assertEqual(json.loads(raw), scoped)

        full = self.base / 'full.json'
        self.cli('--round-two', '--out', full)
        other = plan_feedback.save(journal, board, {**reply, 'text': '重新命名'})
        for args, target in [(('--feedback', token), full), (('--feedback', token), plan),
                             (('--feedback', token), offline), (('--feedback', other), out),
                             (('--round-two',), out)]:
            with self.subTest(args=args, target=target):
                before = target.read_bytes()
                self.cli(*args, '--out', target, expected=2)
                self.assertEqual(target.read_bytes(), before)

        self.save(self.answers, [self.reply(scoped['questions'][0])])
        unused = self.base / 'unused.json'
        for args in [(), ('--round-two',), (token, '--fresh'), (token, '--need-ai'),
                     (token, '--answers', self.answers)]:
            with self.subTest(args=args):
                self.cli('--feedback', *args, '--out', unused, expected=2)
                self.assertFalse(unused.exists())
        self.assertEqual(plan.read_bytes(), original)

    def test_feedback_replans_only_bound_groups_and_invalidates_prior_draft(self):
        self.node('Guide')
        self.node('Archive')
        packet = json.loads(self.cli('--round-two', '--fresh'))
        q, other = sorted(packet['questions'], key=lambda x: x['group'], reverse=True)
        options = [dict(label='By title', preview=['Guide/Readme.txt'], recommended=True),
                   dict(label='By type', preview=['Archive/Guide/Readme.txt'])]
        self.save(self.answers, dict(answers=[self.reply(q, 'uncertain'), self.reply(other)],
            reviewQuestions=[dict(question='File by title or type?', reviewIds=[q['reviewId']], options=options)]))
        self.cli('--answers', str(self.answers), '--fresh')
        board = self.board()
        cards = {g['name']: g for n in board['nodes'] for g in n['groups']}
        card = cards['Guide']
        self.assertEqual(card['status'], 'user')
        self.assertFalse(card['batchEligible'])
        topic = card['reviewQuestion']
        self.assertEqual(topic['options'][1]['label'], 'By type')
        reply = dict(version=1, kind='question', scope=topic['id'], groups=[card['feedbackId']],
                     choice=1, text='Keep the title intact')
        offline = self.base / 'feedback.json'
        self.save(offline, reply)
        before = (self.state / 'decisions.json').read_bytes()
        journal = executor.Journal(self.root)
        token = plan_feedback.save(journal, board, reply)
        self.assertEqual(plan_feedback.save(journal, board, reply), token)
        self.assertEqual(json.loads(self.cli('--feedback'))[0]['status'], 'pending')
        scoped = json.loads(self.cli('--feedback', token))
        self.assertEqual(scoped, json.loads(self.cli('--feedback', str(offline))))
        self.assertEqual(scoped['feedback']['selectedOption']['label'], 'By type')
        self.assertEqual(scoped['feedback']['text'], reply['text'])
        self.assertEqual(list(scoped['units']), q['unitIds'])
        self.assertEqual([x['group'] for x in scoped['questions']], ['Guide'])
        for bad in ([], [self.reply(other)], [self.reply(q), self.reply(q)]):
            self.save(self.answers, bad)
            self.cli('--feedback', token, '--answers', str(self.answers), expected=2)
            self.assertEqual((self.state / 'decisions.json').read_bytes(), before)
        self.save(self.answers, [self.reply(scoped['questions'][0], 'move', target='Archive')])
        self.cli('--feedback', token, '--answers', str(self.answers))
        updated = {g['name']: g for n in self.board()['nodes'] for g in n['groups']}
        self.assertEqual(updated['Guide']['suggest']['target'], str(self.root / 'Archive'))
        self.assertEqual(updated['Archive'], cards['Archive'])
        self.assertNotEqual(updated['Guide']['units'][0]['sourceWitness'], card['units'][0]['sourceWitness'])
        self.assertTrue(updated['Guide']['batchEligible'])
        self.assertEqual(json.loads(self.cli('--feedback'))[0]['status'], 'inactive')
        self.cli('--feedback', token, expected=2)
        self.assertTrue((self.root / 'Guide').is_dir())

    def test_root_notes_are_explicit_private_scoped_and_revision_checked(self):
        self.node('Things')
        journal = executor.Journal(self.root)
        empty = plan_preferences.load(journal)
        self.assertFalse((self.state / 'review').exists())
        note = 'Keep example documentation under Examples'
        entry = dict(revision=empty['revision'], notes=[note])
        for bad in ([note, note], ['a' * 241], [''], [1], list(map(str, range(21)))):
            with self.assertRaises(ValueError):
                plan_preferences.update(journal, dict(entry, notes=bad))
        current = plan_preferences.update(journal, entry)
        with self.assertRaises(ValueError):
            plan_preferences.update(journal, entry)
        self.assertEqual(json.loads(self.cli('--round-two', '--fresh'))['preferences']['rootNotes'], [note])
        self.cli('--fresh')
        self.assertNotIn(note, (self.state / 'decisions.json').read_text(encoding='utf-8'))
        self.assertNotIn(note, ui.render_html(self.root, self.board()))
        other = self.base / 'other'
        other.mkdir()
        self.assertEqual(plan_preferences.load(executor.Journal(other))['notes'], [])
        plan_preferences.update(journal, dict(current, notes=[]))
        self.assertNotIn('rootNotes', json.loads(self.cli('--round-two'))['preferences'])
        path = self.state / 'review' / 'preferences.json'
        self.save(path, {'unrelated': 1})
        with self.assertRaises(ValueError):
            plan_preferences.update(journal, entry)
        self.assertEqual(json.loads(path.read_text()), {'unrelated': 1})

    def test_only_latest_saved_placement_difference_is_shown(self):
        self.node('Guide')
        self.node('Archive')
        packet = json.loads(self.cli('--round-two', '--fresh'))
        q, other = sorted(packet['questions'], key=lambda x: x['group'], reverse=True)
        self.save(self.answers, [self.reply(q, 'move', target='Archive'), self.reply(other)])
        self.cli('--answers', self.answers, '--fresh')
        self.assertNotIn('comparison', self.board())
        self.save(self.answers, [self.reply(q), self.reply(other)])
        self.cli('--answers', self.answers, '--fresh')
        board = self.board()
        self.assertEqual(board['comparison']['removed'], 0)
        changes = [g['previousPlacement'] for n in board['nodes'] for g in n['groups'] if 'previousPlacement' in g]
        self.assertEqual(changes, [dict(status='verified', label='Archive')])
        self.assertNotIn('previousPlacement', self.cli('--round-two'))
        self.cli('--answers', self.answers, '--fresh')
        self.assertNotIn('previousPlacement', json.dumps(self.board()))

    def test_feedback_checks_members_and_keeps_user_decisions_out_of_ai_writes(self):
        for name in ('LoRA', 'AI 模型'):
            self.node(name)
        packet = json.loads(self.cli('--round-two'))
        ids = [q['reviewId'] for q in packet['userDecisions']]
        self.save(self.answers, dict(answers=[], reviewQuestions=[dict(question='Where?', reviewIds=ids,
                  options=[dict(label='unsafe', preview=['../outside'])])]))
        self.cli('--answers', str(self.answers))
        board = self.board()
        cards = [g for n in board['nodes'] for g in n['groups']]
        topic = cards[0]['reviewQuestion']
        self.assertFalse(topic['options'])
        reply = dict(version=1, kind='question', scope=topic['id'],
                     groups=[g['feedbackId'] for g in cards], text='same folder')
        for update in (dict(choice=0), dict(groups=reply['groups'][:1]), dict(text=' '),
                       dict(actions=['move']), dict(kind='plan'), dict(scope='unknown')):
            with self.assertRaises(ValueError):
                plan_feedback.resolve(board, {**reply, **update})
        token = plan_feedback.save(executor.Journal(self.root), board, reply)
        scoped = json.loads(self.cli('--feedback', token))
        self.assertEqual(len(scoped['userDecisions']), 2)
        self.assertFalse(scoped['questions'])
        self.save(self.answers, [{**packet['userDecisions'][0], 'mode': 'keep'}])
        self.cli('--feedback', token, '--answers', str(self.answers), expected=2)
        self.assertFalse((self.state / 'workbench-actions.tsv').exists())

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
        self.assertEqual(len(self.board()['stageConflicts']), 1)
        self.assertEqual(self.board()['protectedNodes'], [])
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
