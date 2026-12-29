"""Directory enumeration and path-normalization cache boundaries."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
import decisions
import name_summary
import safety
from scan_cache import DirectoryScans


class ScanCacheTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        for name in ("visible.txt", "excluded.txt"):
            (self.folder / name).touch()

    def listing(self, scans, folder=None):
        with scans.open(folder or self.folder) as items:
            return sorted(row.name for row in items)

    def test_consumers_filter_the_same_listing_independently(self):
        scans = DirectoryScans()
        with patch.object(os, "scandir", wraps=os.scandir) as read:
            self.assertEqual(decisions.count_files(self.folder, scans=scans, limit=1), 1)
            candidates = []
            name_summary.summarize_sources([self.folder], candidates=candidates, scans=scans,
                                           permit=lambda p: Path(p).name != "excluded.txt")
            self.assertEqual([name for name, _ in candidates], ["visible.txt"])
            shape = decisions.content_shape(self.folder, permit=lambda p: False, scans=scans)
            self.assertEqual(shape["kind"], "empty")
            self.assertEqual(read.call_count, 1)

    def test_partial_error_and_oversize_scans_are_never_reused(self):
        for case in ("partial", "error", "capacity"):
            scans = DirectoryScans(per_dir=1 if case == "capacity" else 100)
            with self.subTest(case=case), patch.object(os, "scandir", wraps=os.scandir) as read:
                if case == "partial":
                    with scans.open(self.folder) as rows:
                        next(rows)
                elif case == "error":
                    with self.assertRaises(PermissionError), scans.open(self.folder) as rows:
                        list(rows)
                        raise PermissionError()
                else:
                    self.listing(scans)
                self.assertEqual(self.listing(scans), ["excluded.txt", "visible.txt"])
                self.assertEqual(read.call_count, 2)

    def test_shape_stops_checks_at_sorted_permitted_file_budget(self):
        for name in ('z.txt', 'a.txt', 'b.txt', 'c.txt'):
            (self.folder / name).touch()
        checked = []
        candidates = []

        def include(path):
            checked.append(Path(path).name)
            return checked[-1] != 'a.txt'

        shape = decisions.content_shape(self.folder, max_files=2, candidates=candidates, count_file=include)
        self.assertTrue(shape['truncated'])
        self.assertEqual([name for name, _ in candidates], ['b.txt', 'c.txt'])
        self.assertEqual(checked, ['a.txt', 'b.txt', 'c.txt'])
        with patch.object(decisions, 'SAMPLE_ENTRY_LIMIT', 2):
            shape = decisions.content_shape(self.folder)
        self.assertEqual(shape['total'], 2)
        self.assertTrue(shape['truncated'])

    def test_sample_shares_file_limit_across_directories_and_prunes_excess_folders(self):
        for name in ('c', 'b', 'a'):
            folder = self.folder / name
            folder.mkdir()
            (folder / 'nested.txt').touch()
        checked = []
        candidates = []

        def permit_folder(path):
            checked.append(Path(path).name)
            return True

        with patch.object(decisions, 'SAMPLE_DIR_LIMIT', 2):
            shape = decisions.content_shape(self.folder, permit=permit_folder,
                                            count_file=lambda p: True, candidates=candidates, max_files=3)
        self.assertEqual(checked, ['a'])
        self.assertEqual(shape['total'], 3)
        self.assertTrue(shape['truncated'])
        self.assertEqual(Path(candidates[-1][1]), self.folder / 'a' / 'nested.txt')

    def test_early_exit_stays_bounded_and_does_not_hide_remaining_entries(self):
        for i in range(50):
            (self.folder / str(i)).touch()
        scans = DirectoryScans()
        with patch.object(os, "scandir", wraps=os.scandir) as read:
            self.assertEqual(decisions.count_files(self.folder, scans=scans, limit=1), 1)
            self.assertEqual(len(self.listing(scans)), 52)
            self.assertEqual(read.call_count, 2)

    def test_changed_or_missing_directory_cannot_replay_old_entries(self):
        scans = DirectoryScans()
        sub = self.folder / "sub"
        sub.mkdir()
        self.assertEqual(self.listing(scans, sub), [])
        stamp = sub.stat().st_mtime_ns
        (sub / "new.txt").touch()
        os.utime(sub, ns=(stamp, stamp + 2000000000))
        self.assertEqual(self.listing(scans, sub), ["new.txt"])
        sub.rename(self.folder / "moved")
        with self.assertRaises(FileNotFoundError):
            self.listing(scans, sub)

    def test_lru_evicts_even_empty_directories(self):
        a, b = self.folder / "a", self.folder / "b"
        a.mkdir()
        b.mkdir()
        scans = DirectoryScans(max_dirs=1)
        with patch.object(os, "scandir", wraps=os.scandir) as read:
            for folder in (a, a, b, a):
                self.assertEqual(self.listing(scans, folder), [])
            self.assertEqual(read.call_count, 3)

    def test_path_check_cache_ends_on_exception_and_never_wraps_execution(self):
        with patch.object(safety, "_normalize", wraps=safety._normalize) as norm:
            with self.assertRaises(PermissionError), safety.read_path_check():
                self.assertEqual(safety.normal(self.folder), safety.normal(str(self.folder)))
                raise PermissionError()
            count = norm.call_count
            self.assertEqual(count, 1 if os.name == "nt" else 2)
            safety.normal(self.folder)
            safety.normal(self.folder)
            self.assertEqual(norm.call_count, count + 2)


if __name__ == "__main__":
    unittest.main()
