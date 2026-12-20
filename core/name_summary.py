"""Compact, bounded summaries of names in already inventoried directories."""
from collections import Counter, defaultdict
import os
import re
import stat
import argparse
import json

MAX_PATHS = 24
MAX_ENTRIES = 240
MAX_PATTERNS = 8
_EP_PATTERNS = (
    (re.compile(r"^(.*?(?<![a-z0-9])s\d{1,2}[ ._-]*e)(\d{1,4})(?!\d)(.*)$", re.I), "episode"),
    (re.compile(r"^(.*?)第(\d{1,4})[集话話期](.*)$", re.I), "episode"),
    (re.compile(r"^(.*?(?<![a-z0-9])(?:ep|episode)[ ._-]*)(\d{1,4})(?!\d)(.*)$", re.I), "episode"),
    (re.compile(r"^(.*?(?<![a-z0-9])part[ ._-]*)(\d{1,4})(?!\d)(.*)$", re.I), "part"),
)
_TAIL_NUM = re.compile(r"^(.*?)([ ._-]+)(\d{1,4})(\.[^.]+)$")
_GENERIC_PREFIX = re.compile(r"^(?:img|vid|video|movie|dsc|scan|screenshot|capture|file|new|copy)[ _.-]*$", re.I)
_DATE_OR_VERSION = re.compile(
    r"(?:\d{4}[-_.]\d{1,2}[-_.]\d{1,2}|(?<![a-z0-9])v(?:er(?:sion)?)?\d+(?:\.\d+)+)$", re.I)


def _classify(name):
    """Return a conservative numbered family key and number, if recognized."""
    for rx, kind in _EP_PATTERNS:
        m = rx.match(name)
        if m:
            prefix, number, suffix = m.groups()
            # Season stays in the key, so S01 and S02 never collapse together.
            key = (prefix + "{" + kind + "}" + suffix).casefold()
            return key, int(number), kind
    # Only explicit trailing numbers; keep the title, extension and all other
    # tokens (years/versions/languages) intact. Generic IMG_ families excluded.
    m = _TAIL_NUM.match(name)
    if m and not _DATE_OR_VERSION.search(os.path.splitext(name)[0]):
        prefix, sep, number, ext = m.groups()
        if (prefix.strip(" ._-") and not _GENERIC_PREFIX.match(prefix)
                and not 1900 <= int(number) <= 2099):
            return (prefix + sep + "{n}" + ext).casefold(), int(number), "number"
    return None


def _intervals(values, cap=12):
    vals = sorted(set(values))
    if not vals:
        return []
    out = []
    start = prev = vals[0]
    for n in vals[1:]:
        if n == prev + 1:
            prev = n
            continue
        out.append([start, prev])
        start = prev = n
        if len(out) >= cap:
            break
    if len(out) < cap:
        out.append([start, prev])
    return out[:cap]


def summarize_sources(paths, max_entries=MAX_ENTRIES, max_samples=2,
                      permit=None, max_paths=MAX_PATHS, *, candidates=None, scans=None):
    """Summarize confirmed file/directory paths without walking subtrees.

    A directory contributes immediate permitted files; a file contributes its
    own basename. At most `max_paths` source paths and `max_entries` directory
    entries are considered. The caller's permit callback is checked on paths
    and every child before its name is included.
    """
    from safety import assert_no_links, is_reparse, SafetyError

    directory_rows = []
    aggregate = defaultdict(lambda: defaultdict(list))
    observed = []
    all_paths = sorted({os.path.abspath(os.fspath(raw)) for raw in paths
                        if isinstance(raw, (str, os.PathLike))})
    truncated_paths = len(all_paths) > max_paths
    if truncated_paths and max_paths > 0:
        # Evenly sample the path set so the summary does not privilege the
        # first node/group encountered.
        indexes = {round(i * (len(all_paths) - 1) / (max_paths - 1))
                   for i in range(max_paths)} if max_paths > 1 else {len(all_paths) // 2}
        all_paths = [all_paths[i] for i in sorted(indexes)]
    elif max_paths <= 0:
        all_paths = []
    file_groups = defaultdict(set)
    directory_sources = set()
    for path in all_paths:
        try:
            assert_no_links(path)
            if permit is not None and not permit(path):
                continue
            info = os.stat(path, follow_symlinks=False)
            if getattr(info, "st_file_attributes", 0) & 0x400:
                continue
            if stat.S_ISDIR(info.st_mode):
                directory_sources.add(path)
            elif stat.S_ISREG(info.st_mode):
                file_groups[os.path.dirname(path)].add(os.path.basename(path))
        except (OSError, SafetyError):
            continue
    source_specs = [(path, None) for path in sorted(directory_sources)]
    source_specs.extend((path, sorted(names, key=str.casefold))
                        for path, names in sorted(file_groups.items())
                        if path not in directory_sources)
    source_specs.sort(key=lambda x: x[0].casefold())
    for path, selected_names in source_specs:
        row = {"path": path, "count": 0, "exceptions": [],
               "scope": "immediate" if selected_names is None else "selected",
               "truncated": False}
        files = []
        try:
            assert_no_links(path)
            if permit is not None and not permit(path):
                continue
            info = os.stat(path, follow_symlinks=False)
            if getattr(info, "st_file_attributes", 0) & 0x400:
                continue
            if stat.S_ISDIR(info.st_mode) and selected_names is None:
                with (scans.open(path) if scans else os.scandir(path)) as scan:
                    considered = 0
                    for item in scan:
                        considered += 1
                        if considered > max_entries:
                            row["truncated"] = True
                            break
                        try:
                            child_path = os.path.join(path, item.name)
                            if permit is not None and not permit(child_path):
                                continue
                            if is_reparse(child_path):
                                continue
                            if item.is_file(follow_symlinks=False):
                                files.append(item.name)
                        except OSError:
                            continue
            elif stat.S_ISDIR(info.st_mode) and selected_names is not None:
                if len(selected_names) > max_entries:
                    row["truncated"] = True
                    selected_names = selected_names[:max_entries]
                for name in selected_names:
                    child_path = os.path.join(path, name)
                    try:
                        if permit is not None and not permit(child_path):
                            continue
                        if is_reparse(child_path):
                            continue
                        if os.path.isfile(child_path):
                            files.append(name)
                    except OSError:
                        continue
            else:
                continue
            files.sort(key=str.casefold)
        except (OSError, SafetyError):
            row["unreadable"] = True

        # Keep witnesses and summary on exactly the same bounded sample.
        if candidates is not None and not row.get("unreadable"):
            candidates.extend((name, os.path.join(path, name)) for name in files)
        row["count"] = len(files)
        indexed = {}
        for name in files:
            found = _classify(name)
            if found:
                key, number, _ = found
                indexed[name] = key
                aggregate[key][len(directory_rows)].append(number)
        observed.append((files, indexed))
        directory_rows.append(row)

    # Discard patterns that occur only once in the entire group: they are
    # isolated names, not evidence of a naming family.
    ranked = [(key, sources, sum(map(len, sources.values()))) for key, sources in aggregate.items()]
    ranked = sorted((item for item in ranked if item[2] >= 2), key=lambda item: (-item[2], item[0]))[:MAX_PATTERNS]
    shown = {key for key, _, _ in ranked}
    for row, (files, indexed) in zip(directory_rows, observed):
        extensions, branches = {}, {}
        for name in files:
            if indexed.get(name) in shown:
                continue
            stem, ext = os.path.splitext(name.casefold())
            extensions.setdefault(ext, name)
            branches.setdefault((ext, re.sub(r"\d+", "#", stem)[:24]), name)
        row["exceptions"] = list(dict.fromkeys([*extensions.values(), *branches.values()]))[:max_samples]

    cross = []
    for key, sources, count in ranked:
        per_dir = []
        number_sets = []
        duplicates = 0
        for index, values in sources.items():
            row = {"sourceIndex": index, "ranges": _intervals(values), "count": len(values)}
            repeated = len(values) - len(set(values))
            if repeated:
                row["duplicates"] = repeated
                duplicates += repeated
            per_dir.append(row)
            number_sets.append(set(values))
        multiplicity = Counter(n for values in number_sets for n in values)
        overlap = {n for n, count in multiplicity.items() if count >= 2}
        distinct = sorted(multiplicity)
        gaps = _intervals([n for n in range(distinct[0], distinct[-1] + 1)
                           if n not in multiplicity], cap=4) if len(distinct) > 1 else []
        cross_row = {"pattern": key, "count": count, "ranges": _intervals(distinct)}
        if len(directory_rows) > 1:
            cross_row["directories"] = per_dir
        elif duplicates:
            cross_row["duplicates"] = duplicates
        if overlap:
            cross_row["overlap"] = _intervals(overlap, cap=4)
        if gaps:
            cross_row["gaps"] = gaps
        cross.append(cross_row)
    return {"scope": "confirmed S2 paths only; immediate files for directory paths",
            "sampleCompleteness": "bounded sample; absence does not mean absent from source",
            "excluded": "single occurrences, generic camera-name sequences, and trailing years are not inferred as patterns",
            "directoryLimit": max_paths, "entryLimitPerDirectory": max_entries,
            "truncatedDirectories": truncated_paths,
            "directories": directory_rows, "patternsAcrossDirectories": cross}


def summarize_directories(paths, max_entries=MAX_ENTRIES,
                          max_samples=2, permit=None, max_paths=MAX_PATHS):
    """Compatibility alias for callers that pass known directories."""
    return summarize_sources(paths, max_entries=max_entries,
                             max_samples=max_samples, permit=permit,
                             max_paths=max_paths)


def main(paths=None, permit=None):
    """Emit a standalone bounded name inventory for explicit S2 paths.

    The CLI form is `python -m name_summary PATH [PATH ...]`; application
    dispatchers may pass `paths` and a policy-aware `permit` callback.
    """
    if paths is None:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("paths", nargs="+", help="explicit S2 files or directories")
        args = parser.parse_args()
        paths = args.paths
    if permit is None:
        # A direct CLI call has no decisions context. Reuse the scan policy
        # for each source directory, including inherited markers and skips.
        from executor import guard
        from safety import SafetyError
        from scan_tree import scan_protection
        contexts = {}

        def permit(path):
            folder = path if os.path.isdir(path) else os.path.dirname(path)
            try:
                if folder not in contexts:
                    contexts[folder] = scan_protection(folder)
                root, protection = contexts[folder]
                if path != folder:
                    guard(path, root, protection)
                return True
            except (OSError, SafetyError):
                return False

    print(json.dumps(summarize_sources(paths, permit=permit),
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
