"""Bounded directory listings scoped to a single read-only decision or board build."""
from collections import OrderedDict
from contextlib import contextmanager
from itertools import chain, islice
import os
import stat


def _identity(path):
    info = os.stat(path, follow_symlinks=False)
    if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise NotADirectoryError(path)
    return (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size)


class DirectoryScans:
    """Share only complete enumerations. Never cache permission decisions or open handles."""

    def __init__(self, max_dirs=512, max_entries=32768, per_dir=10000):
        self._cache = OrderedDict()
        self._count = 0
        self._max_dirs = max_dirs
        self._max_entries = max_entries
        self._per_dir = min(per_dir, max_entries)

    @contextmanager
    def open(self, path, *, peek=False):
        # Keep exact paths: a DirEntry retains the spelling of its original path.
        path = os.fspath(path)
        before = _identity(path)
        cached = self._cache.pop(path, None)
        if cached is not None:
            stamp, entries = cached
            if stamp == before:
                self._cache[path] = cached
                yield iter(entries)
                return
            self._count -= len(entries)

        rows = []
        complete = False

        def collect(stream):
            nonlocal complete
            for entry in stream:
                if len(rows) <= self._per_dir:
                    rows.append(entry)
                yield entry
            complete = True

        with os.scandir(path) as stream:
            scan = collect(stream)
            # A count often stops at the first file. Finish only small directories
            # up front, preserving early exit on large or slow trees.
            if peek:
                scan = chain(list(islice(scan, 32)), scan)
            yield scan
        if not complete or len(rows) > self._per_dir or not self._max_dirs:
            return
        if _identity(path) != before:
            return
        while self._cache and (len(self._cache) >= self._max_dirs
                               or self._count + len(rows) > self._max_entries):
            _, (_, dropped) = self._cache.popitem(last=False)
            self._count -= len(dropped)
        self._cache[path] = before, rows
        self._count += len(rows)
