#!/usr/bin/env python3
"""验证机制与查询能力的测试。不依赖网络。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
CORE = HERE.parent / "core"
sys.path.insert(0, str(CORE))

import decisions as D  # noqa: E402


class TestVerifyCases(unittest.TestCase):
    """verify.py 的用例执行逻辑。"""

    def setUp(self):
        import verify
        import rules  # Import before stdout capture; the CLI module configures encoding.
        self.V = verify

    def test_stem_case(self):
        case = {"kind": "stem", "name": "编程课程合集", "expect": "编程课程"}
        ok, msg = self.V.run_case(case, D)
        self.assertTrue(ok, msg)

    def test_shape_case(self):
        with tempfile.TemporaryDirectory() as d:
            for i in range(8):
                (Path(d) / f"x{i}.exe").write_text("x", encoding="utf-8")
            case = {"kind": "shape", "path": d, "expect": "installer"}
            ok, msg = self.V.run_case(case, D)
            self.assertTrue(ok, msg)

    def test_shape_case_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            for i in range(8):
                (Path(d) / f"x{i}.mp4").write_text("x", encoding="utf-8")
            case = {"kind": "shape", "path": d, "expect": "installer"}
            ok, msg = self.V.run_case(case, D)
            self.assertFalse(ok)

    def test_missing_path_skipped(self):
        case = {"kind": "shape", "path": "/nonexistent/xyz", "expect": "x"}
        ok, msg = self.V.run_case(case, D)
        self.assertIsNone(ok)

    def test_suggest_case_mode(self):
        case = {"kind": "suggest", "group": "随便", "parent": "父",
                "expectMode": "keep"}
        ok, msg = self.V.run_case(case, D)
        self.assertTrue(ok, msg)

    def test_suggest_target_assertion_catches_wrong_destination(self):
        case = {"kind":"suggest", "group":"普通课程资料", "parent":"下载",
                "zones":[{"path":"/courses", "label":"课程区", "depth":1, "files":1}],
                "expectMode":"move", "expectTarget":"/wrong"}
        with patch.object(D, 'CROSS_RULES', [{'keys': ['课程'], 'to': ['课程区']}]):
            self.assertFalse(self.V.run_case(case, D)[0])
            case["expectTarget"] = "/courses"
            self.assertTrue(self.V.run_case(case, D)[0])

    def test_suggest_without_assertions_fails(self):
        self.assertFalse(self.V.run_case({"kind":"suggest", "group":"随便"}, D)[0])

    def test_unknown_kind_skipped(self):
        case = {"kind": "nonsense"}
        ok, msg = self.V.run_case(case, D)
        self.assertIsNone(ok)

    def test_load_cases_from_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.json"
            p.write_text(json.dumps({"cases": [
                {"kind": "stem", "name": "a合集", "expect": "a"}]}),
                encoding="utf-8")
            cases = self.V.load_cases(p)
            self.assertEqual(len(cases), 1)
            self.assertIn("_source", cases[0])

    def test_load_cases_skips_bad_json(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "good.json").write_text(
                json.dumps({"cases": [{"kind": "stem", "name": "x"}]}),
                encoding="utf-8")
            (Path(d) / "bad.json").write_text("{bad", encoding="utf-8")
            cases = self.V.load_cases(d)
            self.assertEqual(len(cases), 1)

    def test_recorded_policy_mapping_is_applied_during_replay(self):
        original = [dict(rule) for rule in D.CROSS_RULES]
        try:
            D.CROSS_RULES[:] = [{'keys': ['VOCALOID', '声库', '音源', '歌声合成'], 'to': ['歌声合成']}]
            with tempfile.TemporaryDirectory() as d:
                path = Path(d) / 'cases.json'
                path.write_text(json.dumps({
                    'policyMapping': {'voice_synth': 'MyVault'},
                    'zones': [{'path': '/vault', 'label': 'MyVault', 'depth': 1, 'files': 2}],
                    'cases': [{'kind': 'suggest', 'group': 'VOCALOID 声库', 'parent': '下载',
                               'zones': [{'path': '/vault', 'label': 'MyVault', 'depth': 1, 'files': 2}],
                               'expectMode': 'move', 'expectTarget': '/vault'}],
                }), encoding='utf-8')
                import argparse
                args = argparse.Namespace(path=str(path), verbose=True)
                from contextlib import redirect_stdout
                from io import StringIO
                output = StringIO()
                with redirect_stdout(output):
                    self.assertEqual(self.V.cmd_run(args), 0)
                self.assertIn('target 期望 /vault / 实际 /vault', output.getvalue())
                self.assertEqual(D.CROSS_RULES, [{'keys': ['VOCALOID', '声库', '音源', '歌声合成'], 'to': ['歌声合成']}])
        finally:
            D.CROSS_RULES[:] = original

    def test_directory_replay_keeps_context_per_source_file(self):
        original = [dict(rule) for rule in D.CROSS_RULES]
        try:
            D.CROSS_RULES[:] = [{'keys': ['VOCALOID', '声库', '音源', '歌声合成'], 'to': ['歌声合成']}]
            with tempfile.TemporaryDirectory() as d:
                base = Path(d)
                for filename, target in (('a.json', 'Vault A'), ('b.json', 'Vault B')):
                    path = base / filename
                    path.write_text(json.dumps({
                        'policyMapping': {'voice_synth': target},
                        'cases': [{'kind': 'suggest', 'group': 'VOCALOID 声库', 'parent': '下载',
                                   'zones': [{'path': f'/{target}', 'label': target, 'depth': 1, 'files': 2}],
                                   'expectMode': 'move', 'expectTarget': f'/{target}'}],
                    }), encoding='utf-8')
                import argparse
                from contextlib import redirect_stdout
                from io import StringIO
                output = StringIO()
                with redirect_stdout(output):
                    self.assertEqual(self.V.cmd_run(argparse.Namespace(path=d, verbose=False)), 0)
                self.assertIn('通过 2 / 2', output.getvalue())
                self.assertEqual(D.CROSS_RULES, [{'keys': ['VOCALOID', '声库', '音源', '歌声合成'], 'to': ['歌声合成']}])
        finally:
            D.CROSS_RULES[:] = original

    def test_valid_decision_example_is_manual_review_not_automated_pass(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'semantic.json'
            path.write_text(json.dumps({'cases': [{
                'kind': 'decision', 'stage': 'S2', 'caseType': 'semantic',
                'evidence': ['installer files'], 'expectedCategory': 'software_installer',
            }]}), encoding='utf-8')
            import argparse
            from contextlib import redirect_stdout
            from io import StringIO
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(self.V.cmd_run(argparse.Namespace(path=str(path), verbose=False)), 0)
            self.assertIn('通过 0 / 0', output.getvalue())
            self.assertIn('待人工判断 1', output.getvalue())

    def test_old_case_file_without_policy_context_remains_supported(self):
        case = {'kind': 'suggest', 'group': 'unknown', 'parent': 'downloads', 'expectMode': 'keep'}
        self.assertTrue(self.V.run_case(case, D)[0])

    def test_record_replays_dependency_and_model_evidence(self):
        with tempfile.TemporaryDirectory(prefix='.organizer-test-', dir=HERE.parent) as tmp:
            base = Path(tmp)
            root = base / 'root'
            source, probe = root / 'Incoming', root / '_organize' / 'probe'
            source.mkdir(parents=True)
            probe.mkdir(parents=True)
            for name in ('editor.exe', 'assets.zip', 'weights.gguf'):
                (source / name).touch()
            (probe / 'group_placement.json').write_text(json.dumps({
                'path': str(source), 'groups': [
                    {'name': 'Set A', 'units': ['editor.exe', 'assets.zip'], 'keep_together': True},
                    {'name': 'Set B', 'units': ['weights.gguf']},
                ],
            }), encoding='utf-8')
            command = [sys.executable, '-B', str(HERE.parent / 'tidy_file_tree.py'), 'verify']
            env = dict(os.environ, LOCALAPPDATA=str(base / 'local'),
                       XDG_STATE_HOME=str(base / 'state'), PYTHONIOENCODING='utf-8')
            output = base / 'cases.json'
            recorded = subprocess.run(command + ['record', '--root', str(root), '--out', str(output)],
                                      env=env, capture_output=True, encoding='utf-8')
            self.assertEqual(recorded.returncode, 0, recorded.stdout + recorded.stderr)
            cases = json.loads(output.read_text(encoding='utf-8'))['cases']
            self.assertTrue(cases[0]['keep_together'])
            self.assertEqual(cases[1]['modelMembers'], ['weights.gguf'])
            replay = subprocess.run(command + ['run', str(output)], env=env,
                                    capture_output=True, encoding='utf-8')
            self.assertEqual(replay.returncode, 0, replay.stdout + replay.stderr)
            self.assertIn('通过 2 / 2', replay.stdout)

    def test_record_and_rule_coverage_use_protected_s4_evaluation(self):
        with tempfile.TemporaryDirectory(prefix='.organizer-test-', dir=HERE.parent) as tmp:
            base = Path(tmp)
            root = base / 'root'
            probe = root / '_organize' / 'probe'
            probe.mkdir(parents=True)
            (probe.parent / 'policy.json').write_text(
                json.dumps({'no_go_zones': ['Excluded'], 'mapping': {'voice_synth': 'MyVault'}}),
                encoding='utf-8')
            for node, label in (('Incoming', 'x7F3 batch'), ('Excluded', 'Protected group')):
                source = root / node / 'Package'
                source.mkdir(parents=True)
                (source / 'fixture.exe').touch()
                record = {'path': str(source.parent), 'groups': [{'name': label, 'units': ['Package']}]}
                (probe / f'group_{node}.json').write_text(json.dumps(record), encoding='utf-8')

            command = [sys.executable, '-B', str(HERE.parent / 'tidy_file_tree.py'), 'verify']
            env = dict(os.environ, LOCALAPPDATA=str(base / 'local'), PYTHONIOENCODING='utf-8')
            coverage = subprocess.run([*command, 'coverage', '--root', str(root)],
                                      env=env, capture_output=True, encoding='utf-8')
            self.assertEqual(coverage.returncode, 0, coverage.stderr)
            self.assertRegex(coverage.stdout, r'总组数\s+1\b')
            self.assertRegex(coverage.stdout, r'未匹配\s+1\b')
            self.assertRegex(coverage.stdout, r'需人工/AI\s+1\b')
            self.assertNotIn('Protected group', coverage.stdout)

            cases_path = base / 'recorded.json'
            record = subprocess.run([*command, 'record', '--root', str(root), '--out', str(cases_path)],
                                    env=env, capture_output=True, encoding='utf-8')
            self.assertEqual(record.returncode, 0, record.stderr)
            text = cases_path.read_text(encoding='utf-8')
            self.assertNotIn('Excluded', text)
            recorded_payload = json.loads(text)
            self.assertEqual(recorded_payload['policyMapping'], {'voice_synth': 'MyVault'})
            self.assertIn('rulePack', recorded_payload)
            cases = self.V.load_cases(cases_path)
            self.assertEqual(len(cases), 1)
            self.assertEqual(cases[0]['shape']['kind'], 'installer')
            replay = subprocess.run([*command, 'run', str(cases_path)],
                                    env=env, capture_output=True, encoding='utf-8')
            self.assertEqual(replay.returncode, 0, replay.stdout + replay.stderr)

    def test_verify_sample_and_score_cli_json_safety_and_validation(self):
        from safety import MARKER_FIELDS, encode_tsv

        with tempfile.TemporaryDirectory(prefix='.organizer-test-', dir=HERE.parent) as tmp:
            base = Path(tmp)
            root = base / 'root'
            state = root / '_organize'
            protected = root / 'NoTouch'
            state.mkdir(parents=True)
            protected.mkdir(parents=True)
            markers = [{'path': str(protected), 'kind': 'NO_TOUCH', 'by': 'user', 'note': '-', 'ts': '-'}]
            (state / 'markers.tsv').write_bytes(encode_tsv(markers, MARKER_FIELDS))

            node = {'path': str(root / 'Incoming'), 'groups': []}
            for index, name in enumerate(('correct', 'wrong', 'missed', 'uncertain', 'blank')):
                mode = 'keep' if name in ('missed', 'uncertain') else 'move'
                node['groups'].append({
                    'id': f'g{index}',
                    'name': name,
                    'units': [str(root / 'Incoming' / f'{name}.txt')],
                    'suggest': {'mode': mode, 'target': str(root / 'Docs'), 'needsCheck': mode == 'keep'},
                })
            snapshot_path = state / 'decisions.json'
            snapshot_path.write_text(json.dumps({'root': str(root), 'nodes': [node]}), encoding='utf-8')

            cmd = [sys.executable, '-B', str(CORE.parent / 'tidy_file_tree.py'), 'verify']
            env = dict(os.environ, LOCALAPPDATA=str(base / 'local'),
                       XDG_STATE_HOME=str(base / 'state'), PYTHONIOENCODING='utf-8')

            # stdout JSON without --out, repeatable with same seed
            first = subprocess.run([*cmd, 'sample', str(snapshot_path), '--count', '5', '--seed', '3'],
                                   env=env, capture_output=True, encoding='utf-8')
            self.assertEqual(first.returncode, 0, first.stderr)
            second = subprocess.run([*cmd, 'sample', str(snapshot_path), '--count', '5', '--seed', '3'],
                                    env=env, capture_output=True, encoding='utf-8')
            self.assertEqual(second.returncode, 0, second.stderr)
            sample_data = json.loads(first.stdout)
            self.assertEqual(sample_data, json.loads(second.stdout))
            self.assertEqual(sample_data['version'], 1)
            self.assertEqual(len(sample_data['rows']), 5)
            self.assertTrue(all('suggest' not in row for row in sample_data['rows']))

            # safe write to new --out file, and refuse overwriting existing file
            sample_out = base / 'sample.json'
            written = subprocess.run(
                [*cmd, 'sample', str(snapshot_path), '--count', '5', '--seed', '3', '--out', str(sample_out)],
                env=env, capture_output=True, encoding='utf-8',
            )
            self.assertEqual(written.returncode, 0, written.stderr)
            self.assertEqual(json.loads(written.stdout), sample_data)
            self.assertEqual(json.loads(sample_out.read_text(encoding='utf-8')), sample_data)

            original_bytes = sample_out.read_bytes()
            overwrite = subprocess.run(
                [*cmd, 'sample', str(snapshot_path), '--count', '5', '--seed', '3', '--out', str(sample_out)],
                env=env, capture_output=True, encoding='utf-8',
            )
            self.assertNotEqual(overwrite.returncode, 0)
            self.assertEqual(sample_out.read_bytes(), original_bytes)

            # refuse writing into protected path and reject invalid count
            blocked = subprocess.run(
                [*cmd, 'sample', str(snapshot_path), '--count', '5', '--seed', '0',
                 '--out', str(protected / 'sample.json')],
                env=env, capture_output=True, encoding='utf-8',
            )
            self.assertNotEqual(blocked.returncode, 0)
            self.assertFalse((protected / 'sample.json').exists())

            bad_count_out = base / 'never_created.json'
            bad_count = subprocess.run(
                [*cmd, 'sample', str(snapshot_path), '--count', '0', '--seed', '0', '--out', str(bad_count_out)],
                env=env, capture_output=True, encoding='utf-8',
            )
            self.assertNotEqual(bad_count.returncode, 0)
            self.assertFalse(bad_count_out.exists())

            # label sample and score via verify score -> JSON on stdout
            labeled = json.loads(sample_out.read_text(encoding='utf-8'))
            for row in labeled['rows']:
                name = row['group']
                if name != 'blank':
                    row.update(
                        expectedMode='uncertain' if name == 'uncertain' else 'move',
                        expectedTarget='Other' if name == 'wrong' else 'Docs',
                        reviewSeconds=10,
                    )
            labeled_path = base / 'labeled.json'
            labeled_path.write_text(json.dumps(labeled, ensure_ascii=False, indent=2), encoding='utf-8')

            scored = subprocess.run([*cmd, 'score', str(snapshot_path), str(labeled_path)],
                                    env=env, capture_output=True, encoding='utf-8')
            self.assertEqual(scored.returncode, 0, scored.stderr)
            report = json.loads(scored.stdout)
            self.assertEqual([report[k] for k in ('correct', 'wrongMove', 'missedMove', 'uncertain', 'unlabeled')],
                             [1, 1, 1, 1, 1])
            self.assertEqual(report['medianReviewSeconds'], 10)
            self.assertEqual(len(report['disagreements']), 2)

            # score rejects invalid sample input
            bad_sample = base / 'bad_sample.json'
            bad_sample.write_text(json.dumps({
                'version': 1,
                'rows': [{'id': labeled['rows'][0]['id'], 'expectedMode': 'move', 'expectedTarget': '../escape'}],
            }), encoding='utf-8')
            bad_score = subprocess.run([*cmd, 'score', str(snapshot_path), str(bad_sample)],
                                       env=env, capture_output=True, encoding='utf-8')
            self.assertNotEqual(bad_score.returncode, 0)
            self.assertIn('无法完成验证', bad_score.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
