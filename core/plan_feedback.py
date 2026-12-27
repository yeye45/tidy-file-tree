"""Versioned review feedback. No instructions in a feedback file are executable."""
import json
import os
from pathlib import Path
import re

from executor import check_artifact_path, write_artifact
from safety import SafetyError, assert_no_links

MAX_BYTES = 4 * 1024 * 1024
TOKEN = re.compile(r'[a-f0-9]{64}')


def text(value, limit, *, optional=False):
    return (isinstance(value, str) and len(value) <= limit and '\0' not in value
            and (optional or bool(value.strip())))


def option_list(raw):
    """Allow only display labels, explanations and illustrative relative paths."""
    if not isinstance(raw, list) or not 1 <= len(raw) <= 5:
        return []
    options = []
    for item in raw:
        if not isinstance(item, dict) or not text(item.get('label'), 80):
            return []
        reason = item.get('reason', '')
        paths = item.get('preview', [])
        if not text(reason, 240, optional=True) or not isinstance(paths, list) or len(paths) > 12:
            return []
        for path in paths:
            if (not text(path, 180) or re.search(r'[:\\\r\n]', path)
                    or any(part in ('', '.', '..') for part in path.split('/'))):
                return []
        options.append(dict(label=item['label'].strip(), reason=reason.strip(), preview=paths,
                            recommended=item.get('recommended') is True))
    if len({item['label'] for item in options}) != len(options) or sum(x['recommended'] for x in options) > 1:
        return []
    return options


def bind_board(board):
    """Use stable group identities and current source witnesses, not display labels."""
    from decisions import _digest
    ids = []
    for node in board['nodes']:
        for group in node['groups']:
            token = _digest([board['root'], node['id'], group['id'], group.get('unitIds'),
                             [u.get('sourceWitness') for u in group['units']], group['status'],
                             group.get('reviewQuestion'), group.get('rename'), group.get('ai'),
                             group['suggest'].get('target'), group.get('why')])
            group['feedbackId'] = token
            ids.append(token)
    board['planId'] = _digest([board['root'], sorted(ids)])


def resolve(board, payload):
    """Reject mismatched, partial or expired questions. Resolve option text locally."""
    if not isinstance(payload, dict) or type(payload.get('version')) is not int or payload['version'] != 1:
        raise SafetyError('无法识别反馈格式')
    if payload.keys() - {'version', 'kind', 'scope', 'groups', 'choice', 'text'}:
        raise SafetyError('反馈中存在未知字段')
    kind, scope = payload.get('kind'), payload.get('scope')
    ids, choice, note = payload.get('groups'), payload.get('choice'), payload.get('text', '')
    if (kind not in ('plan', 'section', 'question') or not text(scope, 512)
            or not text(note, 4000, optional=True) or not (note.strip() or choice is not None)):
        raise SafetyError('请填写整理要求或选择一个选项')
    index = {g['feedbackId']: (n, g) for n in board['nodes'] for g in n['groups']}
    if kind == 'plan':
        if scope != board['planId'] or ids is not None:
            raise SafetyError('整体方案已变化，请重新核对')
        ids = list(index)
    if (not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i in index for i in ids)
            or len(set(ids)) != len(ids)):
        raise SafetyError('反馈范围已变化，请重新核对')
    selected = [index[i] for i in ids]
    result = dict(kind=kind, text=note.strip(), groupCount=len(ids))
    if kind == 'question':
        question = selected[0][1].get('reviewQuestion')
        if question:
            expected = {i for i, (_, g) in index.items() if g.get('reviewQuestion') == question}
            if scope != question['id'] or set(ids) != expected:
                raise SafetyError('问题已变化，请重新核对')
            result['question'] = question['question']
        elif len(ids) != 1 or scope != ids[0] or selected[0][1]['status'] != 'user':
            raise SafetyError('找不到对应的待选问题')
        else:
            result['question'] = selected[0][1]['name']
        if choice is not None:
            options = (question or {}).get('options', [])
            if type(choice) is not int or not 0 <= choice < len(options):
                raise SafetyError('选项已失效')
            result['selectedOption'] = options[choice]
    elif choice is not None:
        raise SafetyError('此反馈不支持预设选项')
    elif kind == 'section':
        # The displayed category can include manual browser drafts. IDs define scope.
        result['displayLabel'] = scope
    pairs = {(n['id'], g['id']) for n, g in selected}
    return result, pairs


def save(journal, board, payload):
    """Append one content-addressed request. Repeated submissions are idempotent."""
    from decisions import _digest
    resolve(board, payload)
    data = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(data) > MAX_BYTES:
        raise SafetyError('反馈过大')
    ident = _digest(payload)
    path = check_artifact_path(journal.state_dir / 'review' / f'feedback-{ident}.json')
    if os.path.lexists(path):
        if read(path) != payload:
            raise SafetyError('同名反馈已存在')
    else:
        write_artifact(path, data)
    return ident


def read(path):
    path = check_artifact_path(path)
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise SafetyError('反馈文件不可用')
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except RecursionError as exc:
        raise SafetyError('反馈格式无效') from exc


def inbox(journal, board, *, pending_groups=None):
    """Index only verified files in the local state directory. Suppress stale text."""
    from decisions import _digest
    folder = journal.state_dir / 'review'
    assert_no_links(folder)
    if not folder.is_dir():
        return []
    entries = []
    for path in sorted(folder.glob('feedback-*.json')):
        ident = path.stem[len('feedback-'):]
        if not TOKEN.fullmatch(ident):
            continue
        try:
            payload = read(path)
            if _digest(payload) != ident:
                raise SafetyError('反馈文件已修改')
            result, _ = resolve(board, payload)
            if pending_groups is not None:
                if payload['kind'] == 'plan':
                    pending_groups.update(g['feedbackId'] for n in board['nodes'] for g in n['groups'])
                else:
                    pending_groups.update(payload['groups'])
            entries.append(dict(id=ident, status='pending', kind=result['kind'], groups=result['groupCount']))
        except (OSError, ValueError, RecursionError):
            entries.append(dict(id=ident, status='inactive'))
    return entries


def load_scope(journal, board, selector):
    from decisions import _digest
    local = bool(TOKEN.fullmatch(selector))
    path = journal.state_dir / 'review' / f'feedback-{selector}.json' if local else Path(selector)
    payload = read(path)
    result, pairs = resolve(board, payload)
    ident = _digest(payload)
    if local and ident != selector:
        raise SafetyError('反馈文件已修改')
    result['id'] = ident
    result['nodeChoices'] = [dict(nodeId=n['id'], groupId=g['id'], name=g['name'])
                             for n in board['nodes'] if n['id'] == 'node-decisions'
                             for g in n['groups'] if (n['id'], g['id']) in pairs]
    return result, pairs


def narrow(packet, request, pairs):
    """Send the host only scoped tasks and their source evidence. Keep candidate zones."""
    packet['feedback'] = request
    ids = set()
    for field in ('questions', 'userDecisions'):
        rows = [q for q in packet[field] if (q['nodeId'], q['groupId']) in pairs]
        packet[field] = rows
        for q in rows:
            ids.update(q['unitIds'])
            if field == 'questions':
                q['replanRequested'] = True
    packet['units'] = {k: v for k, v in packet['units'].items() if k in ids}
    owners = {n for n, _ in pairs}
    packet['conflicts'] = [c for c in packet['conflicts'] if c.get('nodeId') in owners and
                           ('groupId' not in c or (c['nodeId'], c['groupId']) in pairs)]


def validate_answers(nodes, answers, scope):
    """Scoped writes require exactly one current, fully bound reply per AI task."""
    expected = {(n['id'], g['id']): g for n in nodes for g in n['groups']
                if (n['id'], g['id']) in scope and not g['suggest'].get('userDecision')}
    for answer in answers:
        if not isinstance(answer, dict) or not all(isinstance(answer.get(k), str) for k in ('nodeId', 'groupId')):
            raise SafetyError('局部回填必须提供完整的回答标识')
        group = expected.pop((answer['nodeId'], answer['groupId']), None)
        if (not group or answer.get('observationId') != group.get('observationId')
                or answer.get('unitIds') != group.get('unitIds')):
            raise SafetyError('回答超出反馈范围、重复或依据已变化')
    if expected:
        raise SafetyError('局部回填缺少受影响分组的回答')
