import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'core'))

from executor import Journal, guard
from safety import MARKER_FIELDS, SafetyError, encode_tsv, block_kind
import signals


class TestPathProtection(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root = base / 'root'
        self.root.mkdir()
        env = patch.dict(os.environ, {'LOCALAPPDATA': str(base / 'local')})
        env.start()
        self.addCleanup(env.stop)
        self.state = self.root / '_organize'
        self.state.mkdir()
        self.steam = self.root / 'SteamLibrary' / 'steamapps'
        self.steam.mkdir(parents=True)
        self.game = self.root / 'Games' / '游戏'
        self.shots = self.game / 'Screenshots'
        self.shots.mkdir(parents=True)
        self.saves = self.game / 'Saves'
        self.saves.mkdir(parents=True)

    def markers(self, *entries):
        rows = [dict(path=str(path), kind=kind, by='user', note='', ts='')
                for path, kind in entries]
        (self.state / 'markers.tsv').write_bytes(encode_tsv(rows, MARKER_FIELDS))
        return Journal(self.root).protection().markers

    def policy(self, pattern='Games/*/Screenshots'):
        (self.state / 'policy.json').write_text(json.dumps({
            'nested_protection': [{'no_touch': 'Games',
                                   'exceptions': [pattern]}],
        }), encoding='utf-8')
        return Journal(self.root).protection()

    def test_verdict_uses_markers_and_parents_remain_blocked(self):
        private = self.root / '数据'
        secret = self.root / 'working' / 'wx.txt'
        markers = self.markers((private, 'FOREIGN'), (secret, 'SECRET'))
        self.assertEqual(block_kind(private / 'outputs' / 'file.txt', markers), 'FOREIGN')
        self.assertEqual(block_kind(secret.parent, markers, descendants=True), 'SECRET')
        protection = Journal(self.root).protection()
        with self.assertRaises(SafetyError) as error:
            guard(secret.parent, self.root, protection, descendants=True)
        self.assertNotIn(secret.name, str(error.exception))

    def test_policy_exception_is_local_and_absolute_marker_wins(self):
        protection = self.policy()
        self.assertEqual(Path(guard(self.shots, self.root, protection, descendants=True)), self.shots)
        for blocked in (self.steam, self.game, self.saves, self.game / 'outputs',
                        self.game / 'SavesBackup', self.game / 'deep' / 'Saves',
                        self.shots / '.git' / 'cache'):
            with self.subTest(path=blocked), self.assertRaises(SafetyError):
                guard(blocked, self.root, protection)
        protected_file = self.shots / 'wx.txt'
        self.markers((protected_file, 'SECRET'))
        protection = Journal(self.root).protection()
        with self.assertRaises(SafetyError):
            guard(self.shots, self.root, protection, descendants=True)
        with self.assertRaises(SafetyError):
            guard(protected_file, self.root, protection)
        self.markers((self.game, 'NO_TOUCH'))
        with self.assertRaises(SafetyError):
            guard(self.shots, self.root, Journal(self.root).protection())

    def test_saves_are_never_unlocked_by_policy(self):
        protection = self.policy('Games/*/Saves')
        with self.assertRaises(SafetyError):
            guard(self.saves, self.root, protection, descendants=True)
        steam_save = self.steam / 'common' / 'Example' / 'Saves'
        steam_save.mkdir(parents=True)
        (self.state / 'policy.json').write_text(json.dumps({
            'nested_protection': [{'no_touch': 'SteamLibrary/steamapps',
                                   'exceptions': ['SteamLibrary/steamapps/common/*/Saves']}]
        }), encoding='utf-8')
        with self.assertRaises(SafetyError):
            guard(steam_save, self.root, Journal(self.root).protection(), descendants=True)

    def test_nested_summary_and_direct_cli_omit_marked_names(self):
        parent = self.root / 'series'
        inner = parent / parent.name
        private = inner / 'private-fixture'
        private.mkdir(parents=True)
        secret = inner / 'private-file'
        secret.touch()
        self.markers((private, 'SECRET'), (secret, 'SECRET'))
        report = signals.analyze(parent, totals=True)
        self.assertEqual(report['file-count-total'], 0)
        self.assertEqual(report['signals']['inner-file-count'], 0)
        self.assertEqual(report['signals']['inner-dir-count'], 0)
        cli = Path(__file__).resolve().parents[1] / 'tidy_file_tree.py'
        result = subprocess.run([sys.executable, '-B', str(cli), 'scan', str(private),
                                 str(self.root / 'missing'), '--json'], capture_output=True, encoding='utf-8')
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(private.name, result.stdout + result.stderr)
        self.assertEqual([row['complete'] for row in json.loads(result.stdout)], [False, False])

    def test_scan_cache_uses_ancestor_permission_only_for_known_cache_roots(self):
        local = self.root / 'profile' / 'AppData' / 'Local'
        cache = local / 'Temp'
        cache.mkdir(parents=True)
        private = cache / 'private.txt'
        private.write_bytes(b'hidden')
        (cache / 'visible.txt').write_bytes(b'visible')
        self.markers((private, 'SECRET'))
        self.assertFalse(signals.analyze(cache, totals=True)['complete'])
        (self.state / 'policy.json').write_text('{"allow_cache_cleanup":true}', encoding='utf-8')
        cli = Path(__file__).resolve().parents[1] / 'tidy_file_tree.py'
        result = subprocess.run([sys.executable, '-B', str(cli), 'scan', str(cache), '--json', '--size'],
                                capture_output=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report, = json.loads(result.stdout)
        self.assertTrue(report['complete'])
        self.assertTrue(report['size-partial'])
        self.assertEqual(report['file-count-total'], 1)
        self.assertNotIn(private.name, result.stdout)
        self.assertFalse((cache / '_organize').exists())
        with self.assertRaises(SafetyError):
            Journal(cache, allow_system_drive=True)
        for blocked in (local, local / 'UnknownApp' / 'Cache', cache / 'Credentials',
                        cache / '.git', cache / '_organize'):
            blocked.mkdir(parents=True, exist_ok=True)
            self.assertFalse(signals.analyze(blocked, totals=True)['complete'])
        self.markers((cache, 'NO_TOUCH'))
        self.assertFalse(signals.analyze(cache, totals=True)['complete'])

    def test_invalid_pattern_fails_closed(self):
        for pattern in ('Games/../common/*/Screenshots',
                        'Games/**/Screenshots',
                        'Other/common/*/Saves'):
            with self.subTest(pattern=pattern), self.assertRaises(SafetyError):
                self.policy(pattern)

    def test_scan_never_enters_or_counts_explicitly_protected_paths(self):
        foreign = self.root / '数据'
        foreign.mkdir()
        (foreign / 'unlisted.txt').touch()
        secret = self.root / 'wx.txt'
        secret.touch()
        (self.root / 'visible.txt').touch()
        self.markers((foreign, 'FOREIGN'), (secret, 'SECRET'))
        original = signals.os.scandir

        def scandir(path):
            if isinstance(path, (str, Path)) and Path(path) == foreign:
                raise AssertionError('opened FOREIGN directory')
            return original(path)

        with patch.object(signals.os, 'scandir', side_effect=scandir):
            report = signals.analyze(self.root, totals=True)
            skipped = signals.analyze(foreign)
        self.assertTrue(report['complete'])
        self.assertEqual(report['file-count-total'], 1)  # Only visible.txt, never _organize state.
        self.assertFalse(skipped['complete'])
        self.assertNotIn(str(foreign), json.dumps(skipped, ensure_ascii=False))

    def test_execution_blocks_parents_and_can_move_and_undo_screenshots(self):
        foreign = self.root / '数据'
        program = self.root / 'sd-webui'
        secret = self.root / 'wx.txt'
        for folder in (foreign, program):
            folder.mkdir()
        secret.touch()
        sample = self.shots / 'shot.png'
        sample.write_bytes(b'save')
        self.markers((foreign, 'FOREIGN'), (secret, 'SECRET'), (program, 'NO_TOUCH'))
        self.policy()
        registry = Path(__file__).resolve().parents[1] / 'tidy_file_tree.py'

        def cmd(*args):
            return subprocess.run([sys.executable, '-B', '-X', 'utf8', str(registry), *map(str, args)],
                                  capture_output=True, text=True, encoding='utf-8', check=False)

        bypass = cmd('apply', foreign, '--rename', foreign / 'anything', 'renamed', '--dry-run')
        self.assertEqual(bypass.returncode, 1, bypass.stdout + bypass.stderr)
        self.assertIn('FOREIGN', bypass.stdout + bypass.stderr)
        self.assertFalse((foreign / '_organize').exists())
        actions = self.state / 'actions.tsv'
        destination = self.root / '归档'
        parents = [foreign, secret, program, self.steam, self.game]
        actions.write_text('op\tsrc\tdst\treason\n' + ''.join(
            f'rename\t{path}\trenamed\ttest\n' for path in parents) +
            f'move\t{self.shots}\t{destination}\ttest\n', encoding='utf-8')
        dry = cmd('apply', self.root, '--actions', actions, '--dry-run')
        self.assertIn('将执行 1 项，拦截 5 项', dry.stdout, dry.stderr)
        self.assertNotIn(secret.name, dry.stdout + dry.stderr)
        receipt = self.root / 'receipt.json'
        actions.write_text('op\tsrc\tdst\treason\n' +
                           f'move\t{self.shots}\t{destination}\ttest\n', encoding='utf-8')
        preview = cmd('apply', self.root, '--actions', actions, '--dry-run', '--receipt', receipt)
        self.assertEqual(preview.returncode, 0, preview.stdout + preview.stderr)
        moved = cmd('apply', self.root, '--actions', actions, '--receipt', receipt)
        self.assertEqual(moved.returncode, 0, moved.stdout + moved.stderr)
        self.assertFalse(self.shots.exists())
        self.assertEqual((destination / 'Screenshots' / sample.name).read_bytes(), b'save')
        undone = cmd('undo', '--journal', self.state / 'journal.tsv', '--last')
        self.assertEqual(undone.returncode, 0, undone.stdout + undone.stderr)
        self.assertEqual(sample.read_bytes(), b'save')
        self.assertTrue(all(path.exists() for path in parents))
