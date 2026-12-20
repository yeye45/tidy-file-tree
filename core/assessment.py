"""Select groups for independent review and compare labels with a saved S4 run."""

from collections import defaultdict, deque
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import random
from statistics import median

MODES = ('keep', 'move', 'new')


def _read_json_file(path, label):
    from executor import check_artifact_path
    from safety import SafetyError, assert_no_links

    if not isinstance(path, (str, os.PathLike)) or not str(path).strip():
        raise ValueError(f'{label}路径不能为空')
    target = Path(path)
    assert_no_links(target)
    checked = check_artifact_path(target)
    if not checked.is_file():
        raise SafetyError(f'{label}不存在或不是普通文件')
    try:
        return json.loads(checked.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        raise ValueError(f'{label}无法解析: {type(exc).__name__}') from exc


def _validate_snapshot(data):
    if (not isinstance(data, dict) or not isinstance(data.get('root'), str)
            or not data['root'].strip() or not isinstance(data.get('nodes'), list)):
        raise ValueError('需要 S4 decisions.json')
    for node in data['nodes']:
        if (not isinstance(node, dict) or not isinstance(node.get('path'), str)
                or not isinstance(node.get('groups'), list)):
            raise ValueError('快照中的 nodes 结构无效')
        for group in node['groups']:
            if (not isinstance(group, dict) or not isinstance(group.get('id'), str)
                    or not group['id'] or not isinstance(group.get('name'), str)):
                raise ValueError('快照中的 groups 结构无效')
            suggest = group.get('suggest')
            if suggest is not None and not isinstance(suggest, dict):
                raise ValueError('快照中的 suggest 结构无效')
            units = group.get('units')
            if units is not None and not isinstance(units, list):
                raise ValueError('快照中的 units 结构无效')
            count = group.get('n')
            if count is not None and (type(count) is not int or count < 0):
                raise ValueError('快照中的组计数无效')
    return data


def read_snapshot(path):
    from executor import Journal, guard
    from safety import SafetyError, block_kind, within

    data = _validate_snapshot(_read_json_file(path, '快照文件'))
    # A saved decision may predate a user's latest exclusions. Never export
    # labels or examples of a group containing a newly protected member.
    root = Path(data['root'])
    if not root.is_absolute():
        raise SafetyError('快照需要绝对根目录')
    journal = Journal(root, allow_system_drive=True)
    protection = journal.protection(include_skips=True)
    guard(root, root, protection, allow_root=True, allow_container=True)
    for node in data['nodes']:
        parent = root / node['path']
        guard(parent, root, protection, allow_root=parent == root, allow_container=True)
        visible = []
        for group in node['groups']:
            candidates = [parent / group['name']]
            for member in group.get('units') or []:
                value = member.get('path') if isinstance(member, dict) else member
                if not isinstance(value, str) or not value:
                    raise SafetyError('快照中的单元路径无效')
                candidates.append(parent / value)
            suggestion = group.get('suggest') or {}
            if suggestion.get('mode') == 'move' and isinstance(suggestion.get('target'), str):
                candidates.append(root / suggestion['target'])
            if suggestion.get('mode') == 'new':
                name = suggestion.get('newName')
                base = suggestion.get('newParent') or str(root)
                if not isinstance(base, str) or not isinstance(name, str):
                    raise SafetyError('快照中的新目录无效')
                candidates.append(root / base / name)
            if all(within(candidate, root) and not block_kind(candidate, protection.markers, descendants=True)
                   for candidate in candidates):
                visible.append(group)
        node['groups'] = visible
    return data


def read_sample(path):
    data = _read_json_file(path, '样本文件')
    if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('rows'), list):
        raise ValueError('需要 verify sample 生成的样本')
    return data


def relative(path, root):
    if not path:
        return ''
    if os.path.isabs(path):
        try:
            value = os.path.relpath(path, root)
        except ValueError as exc:
            raise ValueError('路径与快照根目录不在同一卷') from exc
    else:
        value = path
    return value.replace('\\', '/').replace(os.sep, '/')


def _normalize_target(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('move/new 样本需要填写相对根目录的 expectedTarget')
    raw = value.strip()
    cleaned = raw.replace('\\', '/')
    if os.path.isabs(raw) or cleaned.startswith('/') or (len(cleaned) >= 2 and cleaned[1] == ':'):
        raise ValueError('expectedTarget 必须为相对根目录的路径')
    parts = [part for part in cleaned.split('/') if part and part != '.']
    if not parts or any(part == '..' for part in parts):
        raise ValueError('expectedTarget 必须为相对根目录的有效路径')
    return '/'.join(parts)


def _normalize_proposed(value):
    if not isinstance(value, str) or not value.strip():
        return ''
    cleaned = value.strip().replace('\\', '/')
    parts = [part for part in cleaned.split('/') if part and part != '.']
    return '/'.join(parts)


def groups(snapshot):
    _validate_snapshot(snapshot)
    root = snapshot['root']
    for node in snapshot['nodes']:
        parent = relative(node['path'], root)
        for group in node['groups']:
            ident = sha256(json.dumps([parent, group['id']], ensure_ascii=False).encode('utf-8')).hexdigest()
            yield ident, parent, group


def make_sample(snapshot, count, seed=0):
    _validate_snapshot(snapshot)
    if type(count) is not int or not 1 <= count <= 500:
        raise ValueError('样本数须在 1–500 之间')
    if type(seed) is not int:
        raise ValueError('随机种子须为整数')
    strata = defaultdict(list)
    for ident, parent, group in groups(snapshot):
        suggest = group.get('suggest') or {}
        stratum = (str(suggest.get('mode', '')), bool(suggest.get('needsCheck')),
                   str(suggest.get('tier', '')))
        raw_units = group.get('units') or []
        examples = []
        for unit in raw_units[:4]:
            unit_path = unit.get('path') if isinstance(unit, dict) else unit
            if isinstance(unit_path, str) and unit_path:
                examples.append(relative(unit_path, snapshot['root']))
        strata[stratum].append({
            'id': ident, 'parent': parent, 'group': group['name'],
            'memberCount': group.get('n', len(raw_units)),
            'examples': examples,
            'expectedMode': None, 'expectedTarget': None, 'reviewSeconds': None,
        })
    rng = random.Random(seed)
    queues = []
    for stratum in sorted(strata):
        rows = sorted(strata[stratum], key=lambda row: row['id'])
        rng.shuffle(rows)
        queues.append(deque(rows))
    selected = []
    while queues and len(selected) < count:
        for queue in queues:
            selected.append(queue.popleft())
            if len(selected) == count:
                break
        queues = [queue for queue in queues if queue]
    rng.shuffle(selected)
    return {'version': 1, 'rows': selected}


def score(snapshot, sample):
    _validate_snapshot(snapshot)
    if not isinstance(sample, dict) or sample.get('version') != 1 or not isinstance(sample.get('rows'), list):
        raise ValueError('需要 verify sample 生成的样本')
    suggestions = {ident: group.get('suggest') or {} for ident, _, group in groups(snapshot)}
    stats = dict(sampleSize=len(sample['rows']), correct=0, wrongMove=0, missedMove=0,
                 uncertain=0, unlabeled=0, unavailable=0, suggestedReview=0)
    seen, durations, disagreements = set(), [], []
    for row in sample['rows']:
        if not isinstance(row, dict):
            raise ValueError('样本行必须是对象')
        ident = row.get('id')
        if not isinstance(ident, str) or not ident:
            raise ValueError('样本行缺少有效 id')
        if ident in seen:
            raise ValueError('样本存在重复 ID')
        seen.add(ident)
        want = row.get('expectedMode')
        if want is None:
            stats['unlabeled'] += 1
            continue
        if not isinstance(want, str) or want not in (*MODES, 'uncertain'):
            raise ValueError('expectedMode 应为 keep、move、new 或 uncertain')
        target = _normalize_target(row.get('expectedTarget')) if want in ('move', 'new') else None
        seconds = row.get('reviewSeconds')
        if seconds is not None:
            if (type(seconds) not in (float, int) or not math.isfinite(seconds) or seconds < 0):
                raise ValueError('reviewSeconds 应为非负数')
            durations.append(seconds)
        suggestion = suggestions.get(ident)
        if not suggestion or suggestion.get('mode') not in MODES:
            stats['unavailable'] += 1
            continue
        if suggestion.get('needsCheck'):
            stats['suggestedReview'] += 1
        if want == 'uncertain':
            stats['uncertain'] += 1
            continue
        mode = suggestion.get('mode')
        if mode == 'new':
            new_parent = suggestion.get('newParent')
            new_name = suggestion.get('newName') if isinstance(suggestion.get('newName'), str) else ''
            if isinstance(new_parent, str) and new_parent.strip():
                proposed_raw = os.path.join(new_parent, new_name)
            else:
                proposed_raw = new_name
        else:
            proposed_raw = suggestion.get('target') if isinstance(suggestion.get('target'), str) else ''
        proposed = _normalize_proposed(relative(proposed_raw, snapshot['root']))
        if want == mode and (want == 'keep' or os.path.normcase(target) == os.path.normcase(proposed)):
            stats['correct'] += 1
            continue
        result = 'missedMove' if want in ('move', 'new') and mode not in ('move', 'new') else 'wrongMove'
        stats[result] += 1
        disagreements.append({'id': ident, 'actualMode': mode, 'actualTarget': proposed, 'result': result})
    evaluated = stats['correct'] + stats['missedMove'] + stats['wrongMove']
    return {**stats, 'evaluated': evaluated,
            'sampleAccuracy': stats['correct'] / evaluated if evaluated else None,
            'wrongMoveRate': stats['wrongMove'] / evaluated if evaluated else None,
            'medianReviewSeconds': median(durations) if durations else None,
            'disagreements': disagreements}
