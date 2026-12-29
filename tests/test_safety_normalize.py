"""Win32 path failures stay local to the entry and never grant write access."""
from argparse import Namespace
from contextlib import contextmanager, redirect_stdout
import ctypes
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'core'))

import decisions
import executor
import progress
import safety
import scan_tree
import signals
import ui


@contextmanager
def unavailable(*paths, result=0):
    """Fail only the requested names. Resolve all other paths through real Win32."""
    kernel = ctypes.windll.kernel32
    original = kernel.GetLongPathNameW
    targets = set(map(Path, paths))

    def resolve(name, buffer, capacity):
        if Path(name) in targets:
            if isinstance(result, Exception):
                raise result
            return result
        return original(name, buffer, capacity)

    with patch.object(kernel, 'GetLongPathNameW', resolve):
        yield


@unittest.skipUnless(os.name == 'nt', 'requires Windows path APIs')
class WindowsNormalizeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='.organizer-test-path-', dir=PROJECT)
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        env = patch.dict(os.environ, LOCALAPPDATA=str(base / 'local'), XDG_STATE_HOME=str(base / 'local'))
        env.start()
        self.addCleanup(env.stop)
        self.root = base / 'root'
        self.root.mkdir()
        self.root = Path(safety.normal(self.root))
        self.source = self.root / 'unverified.txt'
        self.source.write_bytes(b'private')
        self.folder = self.root / 'unverified folder'
        self.folder.mkdir()

    def test_api_failure_never_returns_original_spelling_or_caches_failure(self):
        for result in (0, 32768, 32769, PermissionError('denied'), OSError('sharing violation')):
            with self.subTest(result=result), safety.read_path_check():
                with unavailable(self.source, self.folder, result=result):
                    for path in (self.source, self.folder / 'new' / 'child'):
                        with self.assertRaises(safety.PathResolutionError) as caught:
                            safety.normal(path)
                        self.assertNotIn('unverified', str(caught.exception))
                self.assertEqual(Path(safety.normal(self.source)), self.source)
                new = self.folder / 'new' / 'child'
                self.assertEqual(Path(safety.normal(new)), new)
                self.assertFalse(new.exists())

    def test_denied_stat_is_not_a_missing_destination(self):
        original = os.lstat

        def denied(path, *args, **kwargs):
            if Path(path) == self.folder:
                raise PermissionError('denied')
            return original(path, *args, **kwargs)

        with patch.object(os, 'lstat', denied):
            for path in (self.folder, self.folder / 'new'):
                with self.assertRaises(safety.PathResolutionError):
                    safety.normal(path)

    def test_new_leaf_under_alias_matches_protected_parent(self):
        alias = self.root / 'UNVERI~1'
        original = ctypes.windll.kernel32.GetLongPathNameW

        def expand(name, buffer, capacity):
            if Path(name) == alias:
                buffer.value = str(self.folder)
                return len(buffer.value)
            return original(name, buffer, capacity)

        # Some CI volumes disable short names. Supply the same alias lookup on both.
        original_stat = os.lstat

        def lookup(path, *args, **kwargs):
            return original_stat(self.folder if Path(path) == alias else path, *args, **kwargs)

        with patch.object(os, 'lstat', lookup), patch.object(ctypes.windll.kernel32, 'GetLongPathNameW', expand):
            target = alias / 'new' / 'leaf'
            for kind in ('SECRET', 'FOREIGN', 'NO_TOUCH'):
                markers = [dict(path=str(self.folder), kind=kind)]
                self.assertEqual(safety.block_kind(target, markers), kind)
                with unavailable(alias), self.assertRaises(safety.PathResolutionError):
                    safety.block_kind(target, markers)

    def test_scan_progress_and_size_omit_unverified_entries_and_retry(self):
        visible = self.root / 'visible'
        visible.mkdir()
        (visible / 'kept.txt').write_bytes(b'abc')
        state = self.root / '_organize'
        state.mkdir()
        marker_file = state / 'markers.tsv'
        for marked in (False, True):
            if marked:
                marker_file.write_bytes(safety.encode_tsv(
                    [dict(path=str(self.root / 'private'), kind='SECRET', by='test', note='', ts='')],
                    safety.MARKER_FIELDS))
            with self.subTest(marked=marked), unavailable(self.folder, self.source):
                root, protection = scan_tree.scan_protection(self.root)
                events = list(scan_tree.observations(root, protection, 2))
                page = scan_tree.expand_node(root, protection, '', child_limit=1)
                with patch.object(scan_tree, 'ENTRY_LIMIT', 1):
                    wide = list(scan_tree.observations(root, protection, 2))
                snap = progress.collect_snapshot(root)
                report = signals.analyze(root, totals=True)
                self.assertEqual(snap['unverifiedPaths'], 2)
                self.assertFalse(snap['scan']['error'])
                self.assertIn('visible', [node['name'] for node in snap['nodes']])
                self.assertEqual([row['name'] for row in page['children']], ['visible'])
                for rows in (events, wide):
                    self.assertTrue(any(row.get('name') == 'visible' for row in rows))
                self.assertNotIn('unverified.txt', json.dumps([events, wide, page, snap, report]))
                self.assertNotIn('unverified folder', json.dumps([events, wide, page, snap, report]))
                self.assertTrue(report['size-partial'])
                self.assertEqual(report['unverified-paths'], 2)
                self.assertEqual(report['file-count-total'], 1)
                self.assertIn('仅统计可读取的部分', signals.fmt(report))
                group = dict(units=[dict(source=str(self.source)), dict(source=str(visible))])
                ui.measure_groups(dict(root=str(root), nodes=[dict(groups=[group])]), protection)
                self.assertTrue(group['sizePartial'])
                self.assertEqual(group['sizeBytes'], 3)
            self.assertEqual(marker_file.exists(), marked)
            if marked:
                self.assertNotIn('NO_TOUCH', marker_file.read_text(encoding='utf-8'))
        self.assertEqual(progress.collect_snapshot(self.root)['unverifiedPaths'], 0)
        self.assertIn(self.source.name, [entry['name'] for entry in signals.scan(self.root)])

    def test_authorized_cache_counts_locked_files_without_losing_readable_size(self):
        state = self.root / '_organize'
        state.mkdir()
        (state / 'policy.json').write_text('{"allow_cache_cleanup":true}', encoding='utf-8')
        cache = self.root / 'AppData' / 'Local' / 'Temp'
        cache.mkdir(parents=True)
        locked = [cache / 'locked-a.tmp', cache / 'locked-b.tmp']
        for path in locked:
            path.touch()
        with (cache / 'readable.tmp').open('wb') as f:
            f.truncate(2**24)
        with unavailable(*locked):
            report = signals.analyze(cache, totals=True)
        self.assertTrue(report['complete'])
        self.assertTrue(report['size-partial'])
        self.assertEqual(report['unverified-paths'], 2)
        self.assertEqual(report['file-count-total'], 1)
        self.assertEqual(report['size-gb'], 0.02)
        self.assertNotIn('locked-', json.dumps(report))

    def test_unverified_file_is_not_empty_or_implicitly_movable_with_parent(self):
        child = self.folder / 'locked.txt'
        child.write_bytes(b'data')
        actions = [dict(op='rename', src=str(self.folder), dst='new name')]
        with unavailable(child):
            snap = progress.collect_snapshot(self.folder)
            self.assertEqual(snap['nextStep']['id'], 'retry_paths')
            self.assertEqual(snap['nextStep']['count'], 1)
            report = signals.analyze(self.folder, totals=True)
            self.assertEqual(report['status'], 'unverified')
            self.assertIsNone(report['empty'])
            self.assertTrue(report['size-partial'])
            self.assertNotIn(child.name, signals.fmt(report))
            candidates = []
            shape = decisions.content_shape(self.folder, candidates=candidates)
            self.assertEqual(shape['kind'], 'unknown')
            self.assertTrue(shape['truncated'])
            self.assertEqual(candidates, [])
            ready, blocked = executor.preflight(self.root, actions)
            self.assertEqual((ready, len(blocked)), ([], 1))
        self.assertEqual(len(executor.preflight(self.root, actions)[0]), 1)

    def test_preflight_and_transaction_recheck_source_and_target_parent(self):
        journal = executor.Journal(self.root)
        actions = [dict(op='move', src=str(self.source), dst=str(self.folder))]
        ready, blocked = executor.preflight(self.root, actions, journal)
        self.assertEqual((len(ready), blocked), (1, []))
        for locked in (self.source, self.folder):
            with self.subTest(locked=locked), unavailable(locked):
                ready, blocked = executor.preflight(self.root, actions, journal)
                self.assertEqual((ready, len(blocked)), ([], 1))
                self.assertNotIn('unverified', str(blocked))
                with journal.locked(), self.assertRaises(safety.PathResolutionError):
                    executor.transaction(journal, 'run', 'move', 'move', str(self.source),
                                         str(self.folder / self.source.name), 'fixture')
            self.assertTrue(self.source.is_file())
            self.assertFalse((self.folder / self.source.name).exists())
            self.assertFalse(journal.unresolved())

    def test_recovery_and_undo_wait_for_path_verification(self):
        journal = executor.Journal(self.root)
        target = self.root / 'renamed.txt'
        rename = executor.rename_noreplace

        def interrupt(src, dst):
            rename(src, dst)
            raise OSError('fixture interruption')

        with journal.locked(), patch.object(executor, 'rename_noreplace', interrupt):
            with self.assertRaises(OSError):
                executor.transaction(journal, 'run', 'rename', 'move', str(self.source), str(target), 'fixture')
        with unavailable(target), self.assertRaises(safety.PathResolutionError):
            executor.recover(Namespace(root=str(self.root)))
        self.assertTrue(journal.unresolved())
        self.assertTrue(target.is_file())
        args = Namespace(journal=str(journal.path), run_id='run', seq=0, last=False, list=False, dry_run=False)
        with redirect_stdout(io.StringIO()):
            executor.recover(Namespace(root=str(self.root)))
            with unavailable(target), self.assertRaises(safety.PathResolutionError):
                executor.undo(args)
            self.assertTrue(target.is_file())
            self.assertFalse(self.source.exists())
            self.assertEqual(executor.undo(args), 0)
        self.assertEqual(self.source.read_bytes(), b'private')


if __name__ == '__main__':
    unittest.main()
