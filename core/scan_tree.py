"""Stream bounded, read-only directory observations to a local browser."""
from bisect import bisect_right
from collections import Counter, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
from urllib.parse import parse_qs, urlsplit
import webbrowser

from executor import Journal, guard, scan_entry
from safety import (PROTECTED_NAMES, PathResolutionError, SafetyError, assert_no_links, block_kind,
                    is_reparse, is_system_attr, key, nested_verdict, normal, read_path_check, within)
from scan_drafts import INTACT_KINDS, inventory, proposals
from signals import VID_EXT, bucket, sig_bin_plus_data, sig_sequence, sig_unity, sig_vm


TEMPLATE = Path(__file__).with_name('scan_tree_ui.html')
ENTRY_LIMIT = 1200
DIRECTORY_LIMIT = 240
EXPAND_LIMIT = 200
EXPAND_MAX_LIMIT = 500
CHILD_ENUM_LIMIT = 50000
KINDS = {'img': 'images', 'vid': 'videos', 'aud': 'audio', 'arc': 'archives', 'doc': 'documents'}


def _child_marker_index(path, protection):
    """Index protection markers targeting direct children of path."""
    markers = getattr(protection, 'markers', None) or ()
    if not markers:
        return (), {}
    parent_key = key(path)
    child_markers = []
    leaf_map = {}
    for item in markers:
        item_key = item.get('_key')
        if item_key is None:
            item_key = key(item['path'])
            item['_key'] = item_key
        if item_key == parent_key:
            continue
        head, leaf = os.path.split(item_key)
        if head == parent_key and leaf:
            child_markers.append(item)
            leaf_map.setdefault(leaf, []).append(item)
    return child_markers, leaf_map


def _direct_child_marker(item_name, item_path, child_markers, leaf_map):
    """Return blocking marker kind for a direct child without scanning unrelated markers."""
    if not child_markers:
        return None
    if os.name == 'nt' and ('~' in item_name or item_name.rstrip(' .') != item_name):
        return block_kind(item_path, child_markers)
    matches = leaf_map.get(os.path.normcase(item_name))
    if not matches:
        return None
    return block_kind(item_path, matches)


def _list_child_dirs(path, root, protection, *, scan_limit=None):
    """List direct subdirectories in deterministic order, omitting SECRET, FOREIGN and _organize."""
    limit = CHILD_ENUM_LIMIT if scan_limit is None else max(1, int(scan_limit))
    child_markers, leaf_map = _child_marker_index(path, protection)
    found = []
    scan_limited = False
    with os.scandir(path) as contents:
        for index, item in enumerate(contents):
            if index >= limit:
                scan_limited = True
                break
            if item.name.casefold() == '_organize':
                continue
            try:
                if not item.is_dir(follow_symlinks=False):
                    continue
                marker = _direct_child_marker(item.name, item.path, child_markers, leaf_map)
            except (OSError, SafetyError):
                continue
            if marker in ('SECRET', 'FOREIGN'):
                continue
            found.append((Path(item.path), marker))
    found.sort(key=lambda child: (child[0].name.casefold(), child[0].name))
    return found, scan_limited


def _has_child_dir(path, root, protection, *, scan_limit=None):
    """Return True if path has any visible direct subdirectory (or hits scan_limit)."""
    limit = CHILD_ENUM_LIMIT if scan_limit is None else max(1, int(scan_limit))
    child_markers, leaf_map = _child_marker_index(path, protection)
    with os.scandir(path) as contents:
        for index, item in enumerate(contents):
            if index >= limit:
                return True
            if item.name.casefold() == '_organize':
                continue
            try:
                if not item.is_dir(follow_symlinks=False):
                    continue
                marker = _direct_child_marker(item.name, item.path, child_markers, leaf_map)
            except (OSError, SafetyError):
                continue
            if marker in ('SECRET', 'FOREIGN'):
                continue
            return True
    return False


def scan_protection(root):
    root = Path(normal(root))
    assert_no_links(root)
    # AppData cannot host a Journal. Read only an explicitly enabled cache
    # through its enclosing profile, including inherited markers and skips.
    appdata = next((p for p in root.parents if p.name.casefold() == 'appdata'), None)
    if appdata and any(part.casefold() in PROTECTED_NAMES for part in root.relative_to(appdata).parts):
        raise SafetyError('扫描根目录位于受保护目录内')
    journal = Journal(appdata.parent if appdata else root, allow_system_drive=True)
    protection = journal.protection(inherit_cache_cleanup=True, include_skips=True)
    with read_path_check():
        if appdata:
            allowed, _ = nested_verdict(root, allow_cache_cleanup=protection.allow_cache_cleanup,
                                        nested_rules=protection.nested_rules)
            if not allowed or not root.is_dir() or is_system_attr(root):
                raise SafetyError('仅可查看已启用清理的缓存目录')
        guard(root, journal.root, protection, allow_root=appdata is None, allow_container=True)
    return root, protection


def inspect_level(path, root, protection):
    """Check names and shallow structure, omitting protected entries before classification."""
    entries, children = [], []
    hidden = 0
    limited = False
    with os.scandir(path) as contents:
        for index, item in enumerate(contents):
            if index == ENTRY_LIMIT:
                limited = True
                break
            is_dir, reason = scan_entry(item, root, protection)
            if is_dir:
                children.append((Path(item.path), reason))
            if reason:
                if reason != 'internal':
                    hidden += 1
                continue
            try:
                size = 0 if is_dir else item.stat(follow_symlinks=False).st_size
            except OSError:
                hidden += 1
                continue
            entries.append({'name': item.name, 'dir': is_dir, 'size': size})
    return entries, sorted(children, key=lambda child: (child[0].name.casefold(), child[0].name)), hidden, limited


def classify(entries, hidden, limited):
    directories = {entry['name'].casefold() for entry in entries if entry['dir']}
    files = [entry for entry in entries if not entry['dir']]
    names = {entry['name'].casefold() for entry in files}
    kind, basis = None, 'mixed'
    sequence = None
    vm = sig_vm(entries)
    if sig_unity(entries)['unity-layout']:
        kind, basis = 'game', 'unity'
    elif vm['vm-layout']:
        kind, basis = 'vm', 'vm'
    elif sig_bin_plus_data(entries)['bin-plus-data'] or (
            {'models', 'custom_nodes'} <= directories and 'main.py' in names) or (
            'comfyui' in directories and directories & {'python_embeded', 'python_embedded'}
            and any(name.startswith('run_') and name.endswith('.bat') for name in names)):
        kind, basis = 'runtime', 'runtime'
    elif not files and directories:
        kind, basis = 'container', 'container'
    elif not entries and not (hidden or limited):
        kind, basis = 'empty', 'empty'
    elif files:
        counts = Counter(bucket(Path(entry['name']).suffix) for entry in files)
        dominant, number = counts.most_common(1)[0]
        if dominant == 'vid':
            sequence = sig_sequence(files).get('sequence')
        if sequence and sequence['ext'] in VID_EXT and sequence['unique-count'] >= .75 * len(files):
            tagged = sum(bool(re.search(r'(?i)(?:s\d{1,2}e\d+|第\s*\d+\s*[集话話])',
                                       entry['name'])) for entry in files)
            kind, basis = ('series' if tagged >= .75 * len(files) else 'videos'), 'sequence'
        elif dominant in KINDS and number >= .8 * len(files):
            kind, basis = KINDS[dominant], 'dominant'
    # An interrupted sample or a mixed directory with nested contents can suggest
    # a type, but cannot establish the purpose of the entire folder.
    partial_layout = basis == 'unity' or (basis == 'vm' and not vm['vm-control-count'])
    review = partial_layout or kind is None or limited or (hidden and basis in ('dominant', 'sequence')) or (
        basis == 'dominant' and (len(files) < 2 or bool(directories)))
    result = {'status': 'review' if review else 'judged', 'kind': kind, 'basis': basis,
              'directBytes': sum(f.get('size', 0) for f in files),
              'files': len(files), 'folders': sum(entry['dir'] for entry in entries),
              'excluded': hidden, 'limited': limited}
    if basis == 'sequence':
        result['sequence'] = {key: sequence[key] for key in ('range', 'unique-count', 'missing')}
    return result


def observations(root, protection, depth):
    """Yield flat node updates in breadth-first order without walking size totals."""
    pending = deque([(root, 0, None, 0, True)])
    levels, incomplete = {}, set()
    next_id = 1
    yield {'event': 'node', 'id': 0, 'parent': None, 'path': str(root),
           'name': root.name or str(root), 'status': 'queued'}
    capped = False
    while pending:
        path, node, parent, level, draftable = pending.popleft()
        yield {'event': 'node', 'id': node, 'status': 'scanning'}
        try:
            if path != root and is_system_attr(path):
                raise SafetyError('protected')
            with read_path_check():
                guard(path, root, protection, allow_root=path == root, allow_container=True)
            entries, children, excluded, limited = inspect_level(path, root, protection)
            scan_limited = False
            if limited and level < depth:
                children, scan_limited = _list_child_dirs(path, root, protection)
            has_more = bool(children) or (level >= depth and limited and _has_child_dir(path, root, protection))
        except SafetyError:
            incomplete.add(parent)
            yield {'event': 'node', 'id': node, 'status': 'skipped', 'reason': 'protected'}
            continue
        except OSError:
            incomplete.add(parent)
            yield {'event': 'node', 'id': node, 'status': 'unreadable'}
            continue
        capped |= limited
        result = classify(entries, excluded, limited)
        at_depth = level >= depth and has_more
        yield {'event': 'node', 'id': node, **result,
               'hasMore': at_depth, 'unloaded': (None if limited else len(children)) if at_depth else 0,
               'nextCursor': None, 'nextOffset': 0, 'scanLimited': scan_limited}
        draftable = draftable and result['kind'] not in INTACT_KINDS
        if draftable:
            episodes, unpaired, hidden = inventory(path, entries, root, protection)
            known = sum(1 + len(episode['subtitles']) for episode in episodes) + len(unpaired)
            levels[node] = {'path': path, 'parent': parent, 'episodes': episodes, 'unpaired': unpaired,
                            'mixed': bool(children) or known < result['files'], 'limited': limited,
                            'excluded': bool(hidden or excluded)}
        if level >= depth:
            capped |= has_more
            continue
        added = 0
        last_name = None
        for child, marker in children:
            if next_id >= DIRECTORY_LIMIT:
                capped = True
                incomplete.add(node)
                yield {'event': 'node', 'id': node, 'hasMore': True,
                       'unloaded': None if scan_limited else (len(children) - added),
                       'nextCursor': last_name, 'nextOffset': added,
                       'scanLimited': scan_limited}
                break
            if marker is None and limited:
                try:
                    with read_path_check():
                        normal(child)
                        if is_reparse(child) or is_system_attr(child):
                            raise SafetyError('protected')
                        guard(child, root, protection, allow_container=True)
                except PathResolutionError:
                    incomplete.add(node)
                    continue
                except SafetyError:
                    marker = 'protected'
                    incomplete.add(node)
                except OSError:
                    incomplete.add(node)
                    yield {'event': 'node', 'id': next_id, 'parent': node, 'name': child.name,
                           'status': 'unreadable', 'reason': None}
                    next_id += 1
                    added += 1
                    last_name = child.name
                    continue
            yield {'event': 'node', 'id': next_id, 'parent': node, 'name': child.name,
                   'status': 'skipped' if marker else 'queued', 'reason': marker}
            if not marker:
                pending.append((child, next_id, node, level + 1, draftable))
            next_id += 1
            added += 1
            last_name = child.name
        if scan_limited and added == len(children):
            incomplete.add(node)
    for node, level in levels.items():
        if level['episodes'] or level['unpaired']:
            yield {'event': 'inventory', 'id': node, 'path': str(level['path']),
                   'episodes': [{key: value for key, value in episode.items() if key != 'variant'}
                                for episode in level['episodes']], 'unpaired': level['unpaired']}
    yield from proposals(levels, incomplete, root, protection)
    yield {'event': 'done', 'limited': capped}


def expand_node(root, protection, rel_path, *, child_limit=EXPAND_LIMIT,
                offset=0, after=None):
    """Read-only, bounded, resumable one-level drill-down inside root."""
    rel = rel_path or ''
    if rel in ('', '.'):
        target = root
    else:
        if os.path.isabs(rel) or (os.name == 'nt' and os.path.splitdrive(rel)[0]):
            raise SafetyError('只能按相对路径逐级展开扫描')
        target = Path(normal(root / rel))
    if not within(target, root, inclusive=True):
        raise SafetyError('展开路径超出扫描根目录')
    if target != root and is_system_attr(target):
        raise SafetyError('命中 Windows 系统属性文件或目录，禁止操作')
    with read_path_check():
        guard(target, root, protection, allow_root=target == root, allow_container=True)
    if isinstance(child_limit, bool):
        raise ValueError('invalid limit')
    page_limit = max(1, min(EXPAND_MAX_LIMIT, int(child_limit)))
    if isinstance(offset, bool):
        raise ValueError('invalid offset')
    start_offset = max(0, int(offset))
    cursor = None if after is None or after == '' else str(after)
    if cursor is not None and '\x00' in cursor:
        raise ValueError('invalid cursor')
    all_children, scan_limited = _list_child_dirs(target, root, protection)
    if cursor is not None:
        keys = [(child.name.casefold(), child.name) for child, _ in all_children]
        start = bisect_right(keys, (cursor.casefold(), cursor))
    else:
        start = min(start_offset, len(all_children))
    # Verify only the page being returned, not every directory on every page.
    # Refill skipped slots and never put a failed name in the resume cursor.
    items = []
    end = start
    while end < len(all_children) and len(items) < page_limit:
        child, marker = all_children[end]
        end += 1
        if marker:
            items.append({
                'name': child.name, 'status': 'skipped', 'reason': marker,
                'hasMore': False, 'unloaded': 0,
            })
            continue
        try:
            with read_path_check():
                normal(child)
                if is_reparse(child) or is_system_attr(child):
                    raise SafetyError('protected')
                guard(child, root, protection, allow_container=True)
            c_entries, c_children, c_excluded, c_limited = inspect_level(child, root, protection)
            res = classify(c_entries, c_excluded, c_limited)
            if c_limited:
                c_has_more = bool(c_children) or _has_child_dir(child, root, protection)
                c_unloaded = None if c_has_more else 0
            else:
                c_has_more = bool(c_children)
                c_unloaded = len(c_children)
            items.append({
                'name': child.name, **res,
                'hasMore': c_has_more, 'unloaded': c_unloaded,
            })
        except PathResolutionError:
            continue
        except SafetyError:
            items.append({
                'name': child.name, 'status': 'skipped', 'reason': 'protected',
                'hasMore': False, 'unloaded': 0,
            })
        except OSError:
            items.append({
                'name': child.name, 'status': 'unreadable',
                'hasMore': False, 'unloaded': 0,
            })
    remaining = len(all_children) - end
    has_more = remaining > 0
    return {
        'children': items,
        'limited': bool(has_more or scan_limited),
        'hasMore': has_more,
        'remaining': None if scan_limited else remaining,
        'totalKnown': len(all_children),
        'offset': start,
        'limit': page_limit,
        'nextOffset': end if has_more else None,
        'nextCursor': items[-1]['name'] if has_more and items else None,
        'scanLimited': scan_limited,
    }


def make_server(root, depth, lang, *, by_size=False):
    token = secrets.token_urlsafe(24)
    page_path = '/' + token + '/'
    template = TEMPLATE.read_text(encoding='utf-8')
    page = template.replace('__SCAN_CONFIG__', json.dumps({'lang': lang, 'depth': depth, 'bySize': by_size},
                                                          ensure_ascii=True).replace('<', r'\u003c')).encode('utf-8')

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.headers.get('Host') != f'127.0.0.1:{self.server.server_port}':
                self.send_error(400)
                return
            parsed = urlsplit(self.path)
            if parsed.path not in (page_path, page_path + 'events', page_path + 'expand'):
                self.send_error(404)
                return
            stream = parsed.path.endswith('/events')
            expanding = parsed.path.endswith('/expand')
            self.send_response(200)
            ctype = 'text/event-stream' if stream else 'application/json' if expanding else 'text/html'
            self.send_header('Content-Type', ctype + '; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'none'; connect-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'")
            if not stream and not expanding:
                self.send_header('Content-Length', str(len(page)))
            if expanding:
                params = parse_qs(parsed.query, keep_blank_values=True)
                rel = params.get('path', [''])[0]
                after = params.get('after', [None])[0]
                raw_offset = params.get('offset', [None])[0]
                raw_limit = params.get('limit', [None])[0]
                try:
                    offset = int(raw_offset) if raw_offset not in (None, '') else 0
                    limit = int(raw_limit) if raw_limit not in (None, '') else EXPAND_LIMIT
                    current_root, current_protection = scan_protection(root)
                    payload = expand_node(current_root, current_protection, rel,
                                          child_limit=limit, offset=offset, after=after)
                except (OSError, ValueError) as exc:
                    if isinstance(exc, SafetyError):
                        message = str(exc)
                    elif isinstance(exc, ValueError):
                        message = '展开参数无效'
                    else:
                        message = '无法读取该子目录'
                    payload = {'error': message}
                body = json.dumps(payload, ensure_ascii=True).encode('utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return
                return
            self.end_headers()
            try:
                if stream:
                    # Re-read markers before every scan, including requests after a refresh.
                    try:
                        current_root, current_protection = scan_protection(root)
                        events = observations(current_root, current_protection, depth)
                    except (OSError, ValueError):
                        events = ({'event': 'stopped'},)
                    for event in events:
                        line = 'data: ' + json.dumps(event, ensure_ascii=True) + '\n\n'
                        self.wfile.write(line.encode('utf-8'))
                        self.wfile.flush()
                else:
                    self.wfile.write(page)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    return server, f'http://127.0.0.1:{server.server_port}{page_path}'


def main(path, depth, lang, *, open_browser=True, by_size=False):
    if not 0 <= depth <= 12:
        raise SafetyError('目录树深度须在 0 到 12 之间')
    root, _ = scan_protection(path)
    server, url = make_server(root, depth, lang, by_size=by_size)
    with server:
        hint = 'Open in a browser. Press Ctrl+C to stop.' if lang == 'en' else '在浏览器打开。按 Ctrl+C 结束。'
        print(url, flush=True)
        print(hint, flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0
