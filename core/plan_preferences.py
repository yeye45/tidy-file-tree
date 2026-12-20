"""Explicit planning notes for one root, independent of feedback and permissions."""
import json
import os

from decisions import _digest
from executor import check_artifact_path, write_artifact
from plan_feedback import read, text
from safety import SafetyError


def _file(journal):
    return journal.state_dir / 'review' / 'preferences.json'


def _validate(notes):
    if (not isinstance(notes, list) or len(notes) > 20
            or any(not text(n, 240) or n != n.strip() or '\n' in n or '\r' in n for n in notes)
            or len(set(notes)) != len(notes)):
        raise SafetyError('偏好须为不重复的短文本，最多 20 条，每条最多 240 字')
    return notes


def load(journal):
    path = _file(journal)
    root = str(journal.root)
    notes = []
    if os.path.lexists(path):
        raw = read(path)
        if (not isinstance(raw, dict) or set(raw) != {'format', 'root', 'notes'}
                or raw.get('format') != 'tidy-file-tree-preferences-v1' or raw.get('root') != root):
            raise SafetyError('偏好文件与整理目录不匹配')
        notes = _validate(raw['notes'])
    return dict(notes=notes, revision=_digest([root, notes]))


def update(journal, payload):
    if not isinstance(payload, dict) or set(payload) != {'revision', 'notes'}:
        raise SafetyError('偏好格式无效')
    current = load(journal)
    if payload['revision'] != current['revision']:
        raise SafetyError('偏好已经更新，请刷新页面后重试')
    notes = _validate(payload['notes'])
    if current['notes'] != notes:
        path = check_artifact_path(_file(journal))
        data = dict(format='tidy-file-tree-preferences-v1', root=str(journal.root), notes=notes)
        write_artifact(path, json.dumps(data, ensure_ascii=False, indent=2).encode('utf-8'),
                       owns_existing=lambda _: load(journal) == current)
    return load(journal)
