"""Mechanical join of round-one units, optional group shards and placement tasks."""
from collections import Counter, defaultdict
import hashlib
import json
import os

from safety import SafetyError, block_kind, key, nested_policy_verdict, normal, within, read_path_check


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def member_path(item):
    if isinstance(item, dict):
        item = item.get("path") or item.get("unit") or item.get("name")
    return item if isinstance(item, str) and item.strip() else None


def paths(node, item):
    """path is the representative. members, when present, lists the entire unit."""
    primary = member_path(item)
    members = item.get("members", []) if isinstance(item, dict) else []
    if not primary or not isinstance(members, list):
        raise SafetyError("单元缺少路径或成员清单无效")
    result = {}
    for value in [primary, *members]:
        value = member_path(value)
        if not value:
            raise SafetyError("单元成员缺少有效路径")
        path = normal(os.path.join(node, value))
        if not within(path, node, inclusive=False):
            raise SafetyError("清点单元超出所属目录")
        result[key(path)] = path
    return list(result.values())


def entries(inventory):
    for field in ("confirmed_units", "loose_files_as_units", "uncertain"):
        items = inventory.get(field, [])
        if not isinstance(items, list):
            raise SafetyError("清点字段必须是数组")
        for item in items:
            yield field, item


def whole(probe):
    return probe.get("action") in ("whole", "keep", "merge", "ask", "uncertain", "unclear", "rename")


class StageRecords:
    """Quarantine every shard of an ambiguous node. Never select by directory order."""
    def __init__(self):
        self.seen = set()
        self.conflicts = set()

    def observe(self, dest, path):
        ident = key(path)
        pair = id(dest), ident
        if pair in self.seen:
            self.conflicts.add(ident)
        self.seen.add(pair)

    def add(self, dest, path, data):
        self.observe(dest, path)
        dest[path] = data

    def discard_conflicts(self, *maps):
        if self.conflicts:
            for mapping in maps:
                for path in list(mapping):
                    if key(path) in self.conflicts:
                        del mapping[path]


def facts(record):
    fields = ("is_unit", "unit_why", "type", "purpose", "actual", "verified_by", "guess",
              "confidence", "evidence", "dependencies", "reason", "why", "version", "unknown",
              "hypothesis", "verification", "confirmation")
    return {k: record[k] for k in fields if k in record} if isinstance(record, dict) else {}


class UnitIndex:
    """Stable physical identity, versioned evidence and ownership across directories."""
    @read_path_check()
    def __init__(self, root, probes, inventories, groups, protection=None):
        self.root = root
        self.by_path = {}
        self.by_id = {}
        self.errors = defaultdict(list)
        self.groups = {}
        self.local = {}
        self.locked = set()
        self.protection = protection
        self._owners = defaultdict(list)
        self._claimants = defaultdict(set)
        self._claimed = Counter()
        self._hidden = set()
        self._unsupported = set()
        for node in sorted(set(probes) | set(inventories)):
            probe = probes.get(node, {})
            try:
                if node in inventories:
                    if probe.get("action") == "whole":
                        self.errors[key(node)].append("完整单元不能同时登记为容器")
                    for field, item in entries(inventories[node]):
                        if isinstance(item, dict) and item.get("unit_count", 1) != 1:
                            if item.get("members"):
                                self.errors[key(node)].append("多路径绑定必须登记为单个单元")
                            continue
                        if field == "confirmed_units" and (not isinstance(item, dict) or not item.get("path")):
                            self._unsupported.add(key(paths(node, item)[0]))
                        self._add(node, probe, item, paths(node, item), field)
                elif whole(probe):
                    self._add(node, probe, {}, [node], "whole")
            except (ValueError, OSError):
                self.errors[key(node)].append("单元清单无效或越界")

        # A confirmed directory and a second independent unit within it overlap.
        for ident, unit in self.by_path.items():
            parent = os.path.dirname(ident)
            while parent != os.path.dirname(parent):
                if parent in self.by_path:
                    for owner in {unit["node"], self.by_path[parent]["node"]}:
                        self.errors[key(owner)].append("单元与上层完整单元重叠")
                    self.locked.update((ident, parent))
                    break
                parent = os.path.dirname(parent)

        # Translate global IDs before computing claims. Project cross-node assignments
        # back to each owner for the existing per-inventory coverage checker.
        for node, record in groups.items():
            self.groups[node] = self._resolve(node, record)
        for node, record in self.groups.items():
            self._local_claims(node, record)
        for node, record in inventories.items():
            if node not in groups and (record.get("schema") == 2 or probes.get(node, {}).get("action") == "split"):
                self.local.setdefault(node, {"groups": []})
        for node, units in self._owners.items():
            for unit in units:
                ident = key(unit["path"])
                if self._claimed[ident] > 1:
                    for claimant in self._claimants[ident]:
                        self.errors[key(claimant)].append("单元重复归入 S3")
                    self.locked.add(ident)
                if self._claimed[ident]:
                    continue
                # An empty or partial legacy S3 still fails coverage. Offer unassigned
                # units for review without pretending the shard was complete.
                target = self.groups.setdefault(node, {"groups": []})
                field = "uncertain" if unit["kind"] == "uncertain" else "solo_units"
                target.setdefault(field, []).append(unit["path"])
                if node not in groups and node in self.local and field == "solo_units":
                    self.local[node].setdefault(field, []).append(unit["path"])

    def sources(self):
        """Candidates only. The caller must still guard the live filesystem."""
        for unit in self.by_id.values():
            path = unit["path"]
            ident = key(path)
            if (ident not in self.locked and ident not in self._unsupported
                    and key(unit["node"]) not in self.errors):
                yield ident, path

    def protected(self, path):
        p = self.protection
        return p and (block_kind(path, p.markers, descendants=True) or
                      not nested_policy_verdict(path, p.nested_rules, descendants=True)[0])

    def _add(self, node, probe, item, members, kind):
        if not all(within(m, self.root, inclusive=False) for m in members):
            raise SafetyError("范围外单元")
        if self.protection:
            from executor import guard
            for path in members:
                if self.protected(path):
                    continue
                try:
                    guard(path, self.root, self.protection, allow_container=True)
                except (OSError, ValueError):
                    self._hidden.update(map(key, members))
                    self.errors[key(node)].append("无法安全核对单元路径")
                    return
        if any(self.protected(m) for m in members):
            if len(members) > 1:
                self._hidden.update(map(key, members))
            return
        uid = "u-" + fingerprint(sorted(map(key, members)))[:24]
        redact = self.protected(node)
        unit = dict(unitId=uid, node=node, path=members[0], members=sorted(members),
                    kind=kind, probe={} if redact else facts(probe), evidence={} if redact else facts(item))
        if kind == "whole":
            unit["boundary"] = probe.get("action")
        unit["version"] = fingerprint(unit)
        self.by_id[uid] = unit
        self._owners[node].append(unit)
        for path in members:
            ident = key(path)
            if ident in self.by_path:
                for owner in {node, self.by_path[ident]["node"]}:
                    self.errors[key(owner)].append("重复登记单元成员")
                self.locked.add(ident)
            self.by_path[ident] = unit
            if len(members) > 1 or kind == "uncertain" or (kind == "whole" and
                    probe.get("action") in ("ask", "unclear", "uncertain")):
                self.locked.add(ident)

    def _resolve(self, node, record):
        def resolve(values):
            if not isinstance(values, list):
                return values
            out = []
            for item in values:
                if isinstance(item, dict) and "unitId" in item:
                    unit = self.by_id.get(str(item["unitId"]))
                    if not unit:
                        self.errors[key(node)].append("无法绑定单元 ID")
                        continue
                    item = unit["path"]
                value = member_path(item)
                if value:
                    try:
                        ident = key(os.path.join(node, value))
                        if ident in self._hidden:
                            self.errors[key(node)].append("单元包含受保护成员")
                            continue
                        if ident in self.by_path:
                            ident = key(self.by_path[ident]["path"])
                        self._claimed[ident] += 1
                        self._claimants[ident].add(node)
                    except (OSError, ValueError):
                        self.errors[key(node)].append("无效的归组路径")
                        continue
                out.append(item)
            return out

        result = {}
        for field in ("solo_units", "uncertain"):
            if not isinstance(record.get(field, []), list):
                self.errors[key(node)].append("独立单元或待核单元格式无效")
                result[field] = []
            else:
                result[field] = resolve(record.get(field, []))
        result["groups"] = []
        if not isinstance(record.get("groups", []), list):
            self.errors[key(node)].append("归组清单无效")
            return result
        for group in record.get("groups") or []:
            if not isinstance(group, dict):
                self.errors[key(node)].append("归组条目无效")
                continue
            row = dict(group)
            if "units" in row:
                row["units"] = resolve(row["units"])
                if isinstance(row["units"], list) and len(row["units"]) != len(group["units"]):
                    continue
            result["groups"].append(row)
        return result

    def _local_claims(self, node, record):
        result = self.local.setdefault(node, {"groups": [], "solo_units": []})
        for items in [record["solo_units"], record["uncertain"],
                      *(g.get("units", g.get("unit_count")) for g in record["groups"])]:
            if not isinstance(items, list):
                result["groups"].append({} if items is None else {"unit_count": items})
                continue
            for item in items:
                value = member_path(item)
                try:
                    unit = self.by_path.get(key(os.path.join(node, value))) if value else None
                except (OSError, ValueError):
                    self.errors[key(node)].append("无法核对归组成员")
                    continue
                if unit and unit["kind"] in ("whole", "uncertain"):
                    continue
                owner = unit["node"] if unit else node
                dest = self.local.setdefault(owner, {"groups": [], "solo_units": []})
                dest["solo_units"].append(unit["path"] if unit else item)

    def evidence(self, node, values):
        units = {}
        for value in values:
            unit = self.by_path.get(key(os.path.join(node, value)))
            if unit:
                units[unit["unitId"]] = unit
        return [units[k] for k in sorted(units)]
