#!/usr/bin/env python3
"""Build the standalone TidyFileTree wiring board from local stage artifacts."""
import argparse
from datetime import datetime
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
from report_nav import with_navigation
import re
import stat
import time
import sys

import decisions
import plan_feedback
from decisions import group_key
from executor import Journal, artifact_has_signature, guard, rename_target, reviewed_identity, write_artifact
import rules
from safety import assert_no_links, block_kind, key, nested_policy_verdict, read_path_check, within

TEMPLATE = Path(__file__).with_name('wire_ui.html')
PLAN_MODULES = ('plan_view', 'plan_edit', 'plan_sample', 'plan_risks', 'plan_list')
ENGLISH_MESSAGES = Path(__file__).with_name('wire_ui.en.json')
TIERS = ('direct', 'verify', 'full')


def read_json(path):
    assert_no_links(path)
    data = path.read_text(encoding='utf-8-sig')
    return json.loads(data)


def allowed_path(path, root, protection, descendants=False, allow_container=False):
    try:
        result = guard(path, root, protection, allow_container=allow_container)
        if descendants and (block_kind(result, protection.markers, descendants=True)
                            or not nested_policy_verdict(result, protection.nested_rules, descendants=True)[0]):
            return None
        return result
    except (OSError, ValueError):
        return None


def load_probes(probe_dir, root, protection):
    assert_no_links(probe_dir)
    probes, inventory, groups = {}, {}, {}
    stages = decisions.StageRecords()
    protected_nodes = []
    seen_protected = set()
    hidden_markers = [m for m in protection.markers if m['kind'] in ('SECRET', 'FOREIGN')]
    if not probe_dir.is_dir():
        return probes, inventory, groups, protected_nodes
    for file in sorted(probe_dir.glob('*.json')):
        if file.name.startswith('dup_') or block_kind(file, protection.markers):
            continue
        try:
            data = read_json(file)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or not isinstance(data.get('path'), str):
            continue
        raw_path = data['path']
        # Container nodes (e.g. C:\Users\<user>\Downloads or Documents with a NO_TOUCH subfolder)
        # remain browsable in the UI; individual movable units are still checked strictly before review.
        try:
            path = guard(raw_path, root, protection, allow_container=True)
        except (OSError, ValueError) as exc:
            # Never leak SECRET paths; expose ordinary protected/toolchain skips so UI stays consistent with S6.
            if not (file.name.startswith(('units_', 'group_')) or
                    (os.path.isabs(raw_path) and block_kind(raw_path, hidden_markers, descendants=True))):
                norm_key = raw_path.casefold()
                if norm_key not in seen_protected:
                    seen_protected.add(norm_key)
                    protected_nodes.append({
                        'name': Path(raw_path).name or raw_path,
                        'path': raw_path,
                        'action': 'skip',
                        'reason': str(exc) if isinstance(exc, ValueError) else '命中保护规则',
                    })
            continue
        data['path'] = path
        dest = inventory if file.name.startswith('units_') else groups if file.name.startswith('group_') else probes
        if dest is groups:
            items = data.get('groups')
            if not isinstance(items, list):
                continue
            data['groups'] = [g for g in items if isinstance(g, dict) and isinstance(g.get('name'), str)]
        stages.add(dest, path, data)
    stages.discard_conflicts(probes, inventory, groups)
    for path in sorted(stages.conflicts):
        protected_nodes.append(dict(name=Path(path).name, path=path, action='conflict', reason='重复阶段产物，等待裁决'))
    return probes, inventory, groups, protected_nodes


def decision_index(snapshot, root):
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get('root'), str):
        return {}
    if key(snapshot['root']) != key(root):
        raise ValueError('decisions.json 属于其他整理根目录')
    index = {}
    for node in snapshot.get('nodes') or []:
        if not isinstance(node, dict) or not isinstance(node.get('path'), str):
            continue
        for group in node.get('groups') or []:
            if isinstance(group, dict) and isinstance(group.get('id'), str):
                index[key(node['path']), group['id']] = group
    return index


def source_witness(path):
    """Bind a board choice to one shallow filesystem observation."""
    if not path:
        return None
    try:
        observed = reviewed_identity(path)
    except (OSError, ValueError):
        return None
    return sha256(json.dumps(observed, sort_keys=True).encode('ascii')).hexdigest()


def view_units(group, node, checked, root, protection, witness_for):
    units = []
    seen = {}
    for value in group.get('units') or []:
        raw = decisions.member_path(value)
        if not isinstance(raw, str) or not raw:
            continue
        try:
            candidate = str(Path(node)/raw)
            if within(candidate, root) and (block_kind(candidate, protection.markers, descendants=True)
                                            or not nested_policy_verdict(candidate, protection.nested_rules, descendants=True)[0]):
                continue
            source = checked.get(key(candidate))
        except (OSError, ValueError):
            source = None
        witness = witness_for(source)
        if witness is None:
            source = None
        leaf = Path(raw).name or raw
        unit_id = source or raw
        seen[unit_id] = seen.get(unit_id, 0) + 1
        units.append({'id': [unit_id, seen[unit_id]], 'label': leaf, 'source': source,
                      'relative': Path(source).relative_to(root).as_posix() if source else None,
                      'sourceWitness': witness})
    return units


def proposal_targets(name, parent, root, protection):
    if not isinstance(name, str) or not name.strip() or name in ('.', '..'):
        return None
    if re.search(r'[\\/:*?"<>|\x00-\x1f]', name) or name.rstrip(' .') != name:
        return None
    if isinstance(parent, str) and parent:
        target = Path(root)/parent/name
    else:
        target = Path(root)/name
    path = allowed_path(str(target), root, protection)
    if not path or (os.path.lexists(path) and not os.path.isdir(path)):
        return None
    return path


def rename_proposal(path, name, root, protection, witness_for):
    try:
        target = rename_target(path, name, root, protection)
    except (OSError, ValueError):
        return {'issue': '新名称无效或目标受保护。'}, None, None
    proposal = {'newName': name}
    if key(path) == key(target):
        return {**proposal, 'issue': '建议名称与当前名称相同。'}, None, None
    if os.path.lexists(target):
        return {**proposal, 'issue': '目标名称已存在。'}, None, None
    try:
        source = guard(path, root, protection, descendants=True)
    except (OSError, ValueError):
        return {**proposal, 'issue': '来源受保护或无法读取。'}, None, None
    witness = witness_for(source)
    if witness is None:
        return {**proposal, 'issue': '无法确认来源身份。'}, None, None
    return {**proposal, 'target': target}, source, witness


def build_board(root, probe_dir, snapshot, protection, *, decision_rules=None):
    witness_for = lru_cache(maxsize=8192)(source_witness)
    probes, inventory, groups, protected_nodes = load_probes(probe_dir, root, protection)
    stage_conflicts = [item for item in protected_nodes if item['action'] == 'conflict']
    protected_nodes = [item for item in protected_nodes if item['action'] != 'conflict']
    review_sets = {}
    snapshots = decision_index(snapshot, root)

    @lru_cache(maxsize=8192)
    def permitted(path):
        with read_path_check():
            return bool(allowed_path(path, root, protection, allow_container=True))

    count_file = decisions.shape_file_filter(protection, permitted)
    scans = decisions.DirectoryScans()
    zones = decisions.collect_zones(root, permit=permitted, min_files=0, count_limit=1,
                                    nested_rules=protection.nested_rules, scans=scans)
    legacy_proposals = {}
    context = None
    if decision_rules is not None and snapshots:
        _, setup = decisions.load_policy_mapping(root)
        if not snapshot.get('contextId'):
            # Legacy drafts may offer a new destination for manual review. Never
            # restore their stale move targets, decisions or free-text notes.
            legacy_proposals = snapshots
            snapshots = {}
        else:
            context = decisions.DecisionContext(zones, decision_rules, setup, protection)
    destinations = {key(z['path']): z for z in zones}
    nodes = []
    unmatched = []
    matched_answers = 0
    withheld_nodes = set()
    comparison = snapshot.get('comparison') if snapshots else None
    compare = (isinstance(comparison, dict) and context is not None
               and snapshot.get('contextId') == context.full
               and type(comparison.get('removed')) is int and comparison['removed'] >= 0
               and isinstance(comparison.get('generated'), str))

    @lru_cache(maxsize=8192)
    def previous_label(old):
        target = allowed_path(Path(root) / old, root, protection)
        return Path(target).relative_to(root).as_posix() if target else None

    index = decisions.UnitIndex(root, probes, inventory, groups, protection)
    known_units = {}
    for ident, candidate in index.sources():
        source = allowed_path(candidate, root, protection, descendants=True)
        if source and os.path.exists(source):
            known_units[ident] = source
    for node in decisions.build_nodes(root, probes, inventory, groups, protection, index=index):
        path = node['path']
        if node['withheld']:
            withheld_nodes.add(key(path))
        if not node['groups']:
            continue
        items = []
        for group in node['groups']:
            record = snapshots.get((key(path), group['id'])) or {}
            question = record.get('reviewQuestion')
            expired = bool(record and context and not context.accepts(snapshot, record, group))
            if expired:
                record = {}
            draft = legacy_proposals.get((key(path), group['id'])) or {}
            proposal = draft.get('suggest') if draft.get('fingerprint') == group['fingerprint'] else None
            if (isinstance(proposal, dict) and proposal.get('mode') == 'new'
                    and proposal.get('needsCheck') is True and not proposal.get('aiJudgement')
                    and not node['withheld'] and not protection.markers):
                target = proposal_targets(proposal.get('newName'), proposal.get('newParent'), root, protection)
                if target:
                    rel = Path(target).relative_to(root)
                    destinations.setdefault(key(target), {'path': target, 'label': rel.as_posix(),
                                                         'depth': len(rel.parts), 'files': 0, 'new': True})
            units = view_units(group, path, known_units, root, protection, witness_for)
            for unit in units:
                if unit['sourceWitness']:
                    unit['sourceWitness'] = decisions._digest([unit['sourceWitness'], group['unitVersion']])
            stored = record.get('suggest') if record.get('fingerprint') == group['fingerprint'] else None
            stored = stored if isinstance(stored, dict) else None
            old_answer = stored.get('aiJudgement') if stored else None
            has_answer = isinstance(old_answer, dict)
            review = decisions.placement_review(
                group['name'], keep_together=group.get('keep_together'),
                member_paths=decisions.group_paths(group),
            )
            current = False
            if review:
                suggestion = review
                if review.get('keepTogether'):
                    source = units[0]['source'] if len(units) == 1 else None
                    intact = source and not group.get('compound') and len(group['units']) == 1 and (
                        os.path.isdir(source) or Path(source).suffix.casefold() in decisions.ARCHIVE_EXT
                    )
                    if not intact:
                        suggestion['reason'] = '请核实组件依赖，并确认可整组移动的完整目录或压缩包'
                        units = [{**unit, 'source': None, 'sourceWitness': None} for unit in units]
            elif record.get('conflictingAnswers'):
                # Conflicting replies must never fall back to a rule-selected destination.
                suggestion = {'needsCheck': True}
            elif (has_answer and decisions.observation_is_current(record, root, permitted)
                  and (stored.get('mode') != 'move' or (isinstance(stored.get('target'), str)
                       and (key(stored['target']) in destinations
                            or decisions.exact_zone(stored['target'], root, protection))))):
                current = True
                suggestion = dict(stored)
            else:
                suggestion, shape, _, _ = decisions.recommend(node, group, zones, decision_rules,
                                                              permitted, scans=scans, count_file=count_file)
                if not suggestion.get('userDecision'):
                    suggestion['needsCheck'] = True
                if has_answer:
                    suggestion['needsCheck'] = True
                    if old_answer.get('observationId'):
                        suggestion['reason'] = '先前 AI 判断的样本已变化，请重新复核。'
                    else:
                        suggestion['reason'] = '旧版 AI 判断仅供参考，请重新复核。'
                        suggestion['tier'] = stored.get('tier')
                        confirmation = old_answer.get('confirmation')
                        confirmation = dict(confirmation) if isinstance(confirmation, dict) else {}
                        suggestion['aiJudgement'] = {**old_answer, 'confirmation': {**confirmation, 'holds': None}}
            if suggestion.get('userDecision'):
                for unit in units:
                    if unit['sourceWitness']:
                        unit['sourceWitness'] = 'user-decision:' + unit['sourceWitness']
            if record.get('appliedFeedback'):
                for unit in units:
                    if unit['sourceWitness']:
                        unit['sourceWitness'] = decisions._digest([unit['sourceWitness'], record['appliedFeedback']])
            ai = suggestion.get('aiJudgement')
            evidence = suggestion.get('evidence')
            if not isinstance(evidence, list):
                evidence = []
            if isinstance(ai, dict):
                matched_answers += 1
            tier = suggestion.get('tier') or suggestion.get('verificationTier') or record.get('tier')
            if tier not in TIERS:
                tier = ai.get('verificationTier') if isinstance(ai, dict) else None
            if tier not in TIERS:
                tier = decisions.verification_tier(group['name'], suggestion)
            destination = None
            if suggestion.get('mode') == 'keep':
                destination = '@keep'
            elif suggestion.get('mode') == 'move' and isinstance(suggestion.get('target'), str):
                zone = destinations.get(key(suggestion['target']))
                if not zone and has_answer:
                    zone = decisions.exact_zone(suggestion['target'], root, protection)
                    if zone:
                        destinations[key(zone['path'])] = zone
                destination = zone['path'] if zone else None
            elif suggestion.get('mode') == 'new':
                path_new = proposal_targets(suggestion.get('newName'), suggestion.get('newParent'), root, protection)
                if path_new:
                    relative = Path(path_new).relative_to(root)
                    zone = destinations.setdefault(key(path_new), {
                        'path': path_new, 'label': relative.as_posix(),
                        'depth': len(relative.parts), 'files': 0, 'new': True})
                    destination = zone['path']
            if suggestion.get('mode') == 'keep' and not suggestion.get('userDecision'):
                kind = next((k for k in ('installer', 'media', 'image', 'code', 'document', 'archive')
                             if any(k in str(e) for e in evidence)), None)
                if kind:
                    unmatched.append((group['name'], kind))
            status = decisions.placement_status(group, record, current=current,
                                                user_choice=bool(suggestion.get('userDecision')))
            if expired and status == 'pending':
                status = 'stale'
            if status == 'verified' and not destination:
                status = 'pending'
            eligible = bool(status == 'verified' and context and not node['withheld']
                            and record.get('unitVersion') == group['unitVersion']
                            and record.get('unitIds') == group['unitIds']
                            and len(units) == len(group['unitIds']) == len(group['units'])
                            and all(u['source'] and u['sourceWitness'] for u in units))
            items.append({
                'status': status, 'batchEligible': eligible, 'relation': group.get('relation'),
                'id': group['id'], 'name': group['name'], 'count': group['n'], 'units': units,
                'unitIds': group.get('unitIds'), 'roundOne': group.get('roundOne'),
                'why': group.get('why'), 'tier': tier, 'ai': ai if isinstance(ai, dict) else None,
                'suggest': {'target': destination, 'label': suggestion.get('targetLabel') or suggestion.get('newName'),
                            'needsCheck': bool(suggestion.get('needsCheck') or suggestion.get('placementPending')),
                            'reason': suggestion.get('reason'),
                            'evidence': evidence}
            })
            previous = record.get('previousPlacement')
            if expired or status == 'stale':
                compare = False
            if compare and isinstance(previous, dict) and not node['withheld'] and stored:
                before = previous.get('status')
                if before in ('absent', 'pending', 'boundary', 'conflict', 'user', 'stale', 'verified'):
                    change = {'status': before}
                    old = previous.get('target')
                    if before == 'verified' and old == '@keep':
                        change['keep'] = True
                    elif before == 'verified' and isinstance(old, str):
                        change['label'] = previous_label(old)
                    items[-1]['previousPlacement'] = change
            if (status == 'user' and context and not node['withheld'] and isinstance(question, dict)
                    and isinstance(question.get('id'), str) and isinstance(question.get('question'), str)
                    and 1 <= len(question['question']) <= 240
                    and record.get('reviewId') == decisions.review_id(
                        node, dict(group, observationId=record.get('observationId')), context.full)):
                options = plan_feedback.option_list(question.get('options'))
                review_sets.setdefault((question['id'], question['question'], decisions._digest(options)), []).append(
                    (record['reviewId'], items[-1], options))
        nodes.append({'id': node['id'], 'path': path, 'name': node['name'], 'groups': items,
                      'action': node.get('action'), 'label': node.get('label') or '',
                      'renameTo': node.get('rename_to'),
                      'confidence': node.get('confidence'),
                      'why': node.get('unit_why') or '',
                      'units': node.get('total_units')})

    # Discard the whole question if any member is missing, hidden or stale.
    for (ident, title, _), members in review_sets.items():
        if decisions._digest(sorted(i for i, _, _ in members)) == ident:
            for _, item, options in members:
                item['reviewQuestion'] = {'id': ident, 'question': title, 'options': options}

    # Rename approval is independent of any S3 moves within the same node.
    # Other node-level choices only need a fallback card when there are no groups.
    grouped_keys = {key(n['path']) for n in nodes}
    node_level_items = []
    for p_path, p_data in sorted(probes.items(), key=lambda pair: pair[0].casefold()):
        if key(p_path) in withheld_nodes:
            continue
        act = str(p_data.get('action') or '')
        if act not in ('rename', 'merge', 'ask', 'uncertain', 'unclear'):
            continue
        if act != 'rename' and (key(p_path) in grouped_keys or key(p_path) in index.by_path):
            continue
        if not os.path.lexists(p_path):
            continue
        leaf = Path(p_path).name or p_path
        rename = None
        if act == 'rename':
            rename, movable, witness = rename_proposal(p_path, p_data.get('rename_to'), root, protection, witness_for)
        else:
            movable = allowed_path(p_path, root, protection, descendants=True)
            witness = witness_for(movable)
            if witness is None:
                movable = None
        if rename is not None:
            why_parts = ['S1 改名建议']
        elif act == 'merge' and p_data.get('merge_target'):
            why_parts = [f"S1 建议合并到：{p_data['merge_target']}"]
        else:
            why_parts = [f"S1 节点级待拍板（action={act}）"]
        if p_data.get('unit_why'):
            why_parts.append(str(p_data['unit_why']))
        ev_list = p_data.get('evidence') if isinstance(p_data.get('evidence'), list) else []
        ev_strs = [str(e) for e in ev_list if e]
        dest_target = None if rename is not None else '@keep'
        dest_label = None
        if act == 'merge' and isinstance(p_data.get('merge_target'), str):
            zone = destinations.get(key(p_data['merge_target']))
            if zone:
                dest_target = zone['path']
                dest_label = zone['label']
        fp = group_key({'name': leaf, 'units': [p_path]})
        item = {
            'id': ('rename:' if rename is not None else 'node:') + fp,
            'status': 'boundary' if act in ('uncertain', 'unclear') else 'user',
            'name': leaf,
            'count': 1,
            'units': [{'id': [movable or p_path, 1], 'label': leaf, 'source': movable,
                       'relative': Path(movable).relative_to(root).as_posix() if movable else None,
                       'sourceWitness': witness}],
            'why': ' · '.join(why_parts),
            'tier': 'verify',
            'ai': None,
            'suggest': {
                'target': dest_target,
                'label': dest_label,
                'needsCheck': True,
                'reason': why_parts[0],
                'evidence': ev_strs or why_parts[1:],
            },
        }
        if rename is not None:
            item['rename'] = rename
        node_level_items.append(item)
    if node_level_items:
        nodes.append({
            'id': 'node-decisions',
            'path': str(root),
            'name': '节点级待拍板（S1）',
            'groups': node_level_items,
            'action': 'ask',
            'label': 'S1 节点级待拍板',
            'renameTo': None,
            'confidence': 'medium',
            'why': '',
            'units': len(node_level_items),
        })

    proposals = decisions.propose_new_categories(unmatched)
    stored = snapshot.get('proposedCategories', {}) if isinstance(snapshot, dict) else {}
    visible_names = {g['name'] for node in nodes for g in node['groups']}
    if (isinstance(stored, dict) and snapshots and not withheld_nodes
            and (not context or snapshot.get('contextId') == context.full)):
        for title, record in stored.items():
            if not isinstance(record, dict):
                continue
            members = record.get('members')
            if isinstance(members, list) and members and all(isinstance(m, str) and m in visible_names for m in members):
                proposals[title] = record
    board = {
        'root': str(root), 'generated': datetime.now().isoformat(timespec='minutes'),
        'caseInsensitive': os.name == 'nt', 'nodes': nodes, 'zones': list(destinations.values()),
        'proposedCategories': proposals, 'matchedAnswers': matched_answers,
        'protectedNodes': protected_nodes, 'stageConflicts': stage_conflicts,
    }
    if compare and not withheld_nodes:
        board['comparison'] = {k: comparison[k] for k in ('generated', 'removed')}
    elif comparison:
        for node in nodes:
            for group in node['groups']:
                group.pop('previousPlacement', None)
    plan_feedback.bind_board(board)
    return board


def render_html(root, data, *, lang='zh-CN', live=False):
    # JSON values cannot end the script element or introduce an HTML tag.
    from html import escape
    if lang not in ('zh-CN', 'en'):
        raise ValueError('Unsupported board language')
    payload = json.dumps(data, ensure_ascii=False).replace('<', r'\u003c')
    template = with_navigation(TEMPLATE.read_text(encoding='utf-8'), 'workbench' if live else None)
    scripts = [TEMPLATE.with_name(name + '.js').read_text(encoding='utf-8') for name in PLAN_MODULES]
    template = template.replace('/*PLAN_VIEW*/', '\n'.join(scripts))
    before, marker, after = template.partition('__TIDY_FILE_TREE_DATA__')
    script_start, locale_marker, script_end = after.partition('__BOARD_MESSAGES__')
    if not marker or not locale_marker:
        raise ValueError('Missing data or language catalog placeholder in board template')
    messages = json.loads(ENGLISH_MESSAGES.read_text(encoding='utf-8'))
    for name in PLAN_MODULES[1:]:
        translations = json.loads(TEMPLATE.with_name(name + '.en.json').read_text(encoding='utf-8'))
        messages.update({k: v for k, v in translations.items() if k not in messages})
    catalog = json.dumps(messages, ensure_ascii=False).replace('<', r'\u003c')
    title = escape(str(root))
    connect_src = "'self'" if live else "'none'"
    head = before.replace('__BOARD_LANG__', lang).replace('__BOARD_CONNECT__', connect_src)
    head = head.replace('__BOARD_LIVE__', json.dumps(live)).replace('__ROOT__', title)
    return (head + payload
            + script_start.replace('__ROOT__', title) + catalog + script_end.replace('__ROOT__', title))


def measure_groups(board, protection, *, seconds=4.0, per_group=5000):
    """Optional, bounded logical bytes. Never use estimates for approval or identity."""
    from signals import _entries

    deadline = time.monotonic() + seconds
    root = board['root']
    for node in board['nodes']:
        for group in node['groups']:
            if group.get('rename') or not group['units']:
                continue
            seen, folders = set(), []
            total = visited = 0
            partial = False
            for unit in group['units']:
                path = unit.get('source')
                if not path:
                    partial = True
                    continue
                if path in seen:
                    continue
                seen.add(path)
                try:
                    with read_path_check():
                        guard(path, root, protection, allow_container=True)
                    info = reviewed_identity(path)
                    if stat.S_ISDIR(info['mode']):
                        folders.append(path)
                    elif stat.S_ISREG(info['mode']):
                        total += info['size']
                    else:
                        partial = True
                except (OSError, ValueError):
                    partial = True
            while folders:
                if visited >= per_group or time.monotonic() >= deadline:
                    partial = True
                    break
                try:
                    directory = folders.pop()
                    guard(directory, root, protection, allow_container=True)
                    for entry, is_dir, reason in _entries(directory, root, protection):
                        if visited >= per_group or time.monotonic() >= deadline:
                            partial = True
                            break
                        visited += 1
                        if reason:
                            partial = True
                        elif is_dir:
                            folders.append(entry.path)
                        else:
                            try:
                                total += entry.stat(follow_symlinks=False).st_size
                            except OSError:
                                partial = True
                except (OSError, ValueError):
                    partial = True
            group['sizeBytes'] = total if total or not partial else None
            group['sizePartial'] = partial
    board['sizeReport'] = True


def board_for_root(journal, *, probe=None, decisions_path=None, sizes=None):
    root = journal.root
    assert_no_links(root)
    policy = rules.load_root_policy(root)
    probe_dir = Path(probe) if probe else journal.state_dir / 'probe'
    protection = journal.protection(policy, include_skips=True, probe=probe_dir)
    guard(root, root, protection, allow_root=True)
    decision_rules = decisions.new_decision_rules()
    rules.apply_to(rules.load_for_root(root, policy=policy), decisions_mod=decision_rules)
    mapping, setup = decisions.load_policy_mapping(root)
    if mapping:
        decisions.apply_policy_mapping(mapping, decision_rules=decision_rules)
    snapshot_path = Path(decisions_path) if decisions_path else journal.state_dir / 'decisions.json'
    snapshot = read_json(snapshot_path) if decisions_path or os.path.lexists(snapshot_path) else None
    board = build_board(root, probe_dir, snapshot, protection, decision_rules=decision_rules)
    board['spaceGoal'] = str(setup.get('goal') or '').startswith(('清理', '先腾空间'))
    if sizes or (sizes is None and (protection.allow_cache_cleanup or board['spaceGoal'])):
        measure_groups(board, protection)
    return board


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', required=True)
    ap.add_argument('--probe')
    ap.add_argument('--decisions', help='S4 decisions.json；默认读取根目录的 _organize/decisions.json')
    ap.add_argument('--out')
    ap.add_argument('--size', action='store_true')
    ap.add_argument('--open', action='store_true')
    ap.add_argument('--no-open', action='store_true', help='仅生成 HTML，不自动打开浏览器')
    ap.add_argument('--lang', choices=('zh-CN', 'en'), default='zh-CN')
    ap.add_argument('--allow-system-drive', action='store_true')
    args = ap.parse_args()

    try:
        journal = Journal(args.root, allow_system_drive=args.allow_system_drive)
        root = journal.root
        board = board_for_root(journal, probe=args.probe, decisions_path=args.decisions, sizes=args.size or None)
        out = Path(args.out) if args.out else journal.state_dir/'ui.html'
        signatures = [f'<title data-i18n="TidyFileTree · {title}">'.encode('utf-8')
                      for title in ('整理方案', '连线工作台')]
        write_artifact(out, render_html(root, board, lang=args.lang).encode('utf-8'),
                       owns_existing=lambda path: any(artifact_has_signature(path, sig) for sig in signatures))
    except (OSError, ValueError) as exc:
        prefix = 'Could not generate the review board' if args.lang == 'en' else '无法生成连线工作台'
        ap.error(f'{prefix}: {exc}')

    count = sum(len(node['groups']) for node in board['nodes'])
    if args.lang == 'en':
        print(f'Created: {out} ({count} groups, {board["matchedAnswers"]} recorded decisions, '
              f'{len(board["proposedCategories"])} suggested categories)')
    else:
        print(f'已生成: {out}（{count} 组，{board["matchedAnswers"]} 份已回填判断，{len(board["proposedCategories"])} 个候选类别）')
    if args.open and not args.no_open:
        if os.name == 'nt':
            os.startfile(str(out))
        else:
            import subprocess
            subprocess.run(['open' if sys.platform == 'darwin' else 'xdg-open', str(out)], check=False)
    return 0


if __name__ == '__main__':
    sys.exit(main())
