"""Persist live board edits separately from actions, previews and permissions."""
import json
import os
from pathlib import Path
import re
import secrets

from decisions import _digest
from executor import check_artifact_path, digest, directory_identity, guard, write_artifact
from plan_feedback import MAX_BYTES, TOKEN
from safety import SafetyError, read_path_check


class Conflict(SafetyError):
    """A newer save or a changed board requires a fresh page."""


class BoardIndex:
    """Retain only the choices on the last board. Never rescan a tree on autosave."""

    def __init__(self, board):
        self.zones = {zone['path'] for zone in board['zones']}
        self.units = {}
        for node in board['nodes']:
            for group in node['groups']:
                rename = group.get('rename')
                for unit in group['units']:
                    ident = _digest([node['id'], group['id'], unit['id']])
                    unit['draftKey'] = ident
                    witness = unit.get('sourceWitness') if unit.get('source') else None
                    self.units[ident] = (witness, rename)

    def validate(self, journal, probe, places, targets, *, restoring):
        if not isinstance(targets, list) or not isinstance(places, list):
            raise SafetyError('无效的草稿')
        zones = self.zones.copy()
        labels = []
        if targets:
            if (any(not isinstance(label, str) for label in targets) or len(set(targets)) != len(targets)):
                raise SafetyError('无效或重复的草稿目录')
            protection = journal.protection(include_skips=True, probe=Path(probe) if probe else None)
            for label in targets:
                try:
                    zones.add(_folder(journal.root, label, protection))
                    labels.append(label)
                except (OSError, ValueError):
                    if not restoring:
                        raise
        result, seen = [], set()
        for item in places:
            if (not isinstance(item, list) or len(item) != 3
                    or not isinstance(item[0], str) or not TOKEN.fullmatch(item[0])
                    or item[0] in seen or any(v is not None and not isinstance(v, str) for v in item[1:])):
                raise SafetyError('无效或重复的草稿条目')
            ident, target, witness = item
            seen.add(ident)
            if ident not in self.units:
                if restoring:
                    continue
                raise Conflict('当前方案中没有此项目')
            current, rename = self.units[ident]
            if target is None and witness is None:
                result.append(item)  # Preserve unresolved choices across unrelated edits.
            elif (current and current == witness and
                  (target == '@keep' or (not rename and target in zones)
                   or (rename and rename.get('target') and target == '@rename:' + rename['target']))):
                result.append(item)
            elif restoring:
                result.append([ident, None, None])
            else:
                raise Conflict('草稿来源或目标已变化')
        return dict(places=result, customTargets=labels,
                    skipped=len(places) != len(result) or len(targets) != len(labels))


def _folder(root, label, protection):
    if not isinstance(label, str) or not 0 < len(label) <= 512:
        raise SafetyError('无效的草稿目录')
    parts = label.split('/')
    for part in parts:
        if (not part or len(part) > 255 or part.endswith((' ', '.'))
                or re.search(r'[\\:*?"<>|\x00-\x1f]', part)
                or re.match(r'(?i)^(_organize|con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9¹²³]) *(\.|$)', part)):
            raise SafetyError('无效的草稿目录')
    path = root.joinpath(*parts)
    with read_path_check():
        guard(path, root, protection, allow_container=True)
        ancestor = path
        while ancestor != root and not os.path.lexists(ancestor):
            ancestor = ancestor.parent
        if not ancestor.is_dir():
            raise SafetyError('草稿目录或其父级不是文件夹')
    return str(path)


def _read_checked(path):
    if not path.is_file():
        raise SafetyError('草稿文件不可用')
    with path.open('rb') as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise SafetyError('草稿过大')
    return raw


def _current(journal):
    path = journal.state_dir / 'review' / 'draft.json'
    owner = dict(format='tidy-file-tree-draft-v1', root=str(journal.root),
                 rootId=directory_identity(journal.root))
    if not os.path.lexists(path):
        return path, owner, None, _digest(owner)
    raw = _read_checked(check_artifact_path(path))
    record = json.loads(raw)
    if (not isinstance(record, dict) or set(record) != {*owner, 'version', 'places', 'customTargets'}
            or any(record[k] != v for k, v in owner.items())
            or not isinstance(record['version'], str) or not TOKEN.fullmatch(record['version'])):
        raise SafetyError('草稿文件与整理目录不匹配')
    return path, owner, record, digest(raw)


def load(journal, index, probe=None):
    _, _, record, revision = _current(journal)
    if record is None:
        return dict(places=[], customTargets=[], revision=revision)
    draft = index.validate(journal, probe, record['places'], record['customTargets'], restoring=True)
    return dict(draft, revision=revision)


def update(journal, index, payload, probe=None):
    if (not index or not isinstance(payload, dict)
            or set(payload) != {'revision', 'places', 'customTargets'}):
        raise SafetyError('无效的工作台草稿')
    path, owner, current, revision = _current(journal)
    if payload['revision'] != revision:
        raise Conflict('草稿已经更新')
    draft = index.validate(journal, probe, payload['places'], payload['customTargets'], restoring=False)
    # A fresh version even for clear/undo prevents old tabs from matching again.
    record = dict(owner, version=secrets.token_hex(32), places=draft['places'], customTargets=draft['customTargets'])
    data = json.dumps(record, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(data) > MAX_BYTES:
        raise SafetyError('草稿过大')
    if current is None:
        check_artifact_path(path)

    def unchanged(checked):
        # write_artifact has already checked this path against current protection.
        if current is None or digest(_read_checked(checked)) != revision:
            raise Conflict('草稿已经更新')
        return True

    with journal.locked(prepare=False):
        if (directory_identity(journal.root) != owner['rootId']
                or (current is not None and not os.path.lexists(path))):
            raise Conflict('草稿已经更新')
        write_artifact(path, data, owns_existing=unchanged)
    return dict(revision=digest(data))
