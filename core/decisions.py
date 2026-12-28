#!/usr/bin/env python3
"""
decisions.py —— 生成决策界面的数据，含新建分类的归属规划

核心逻辑：
  1. 读 probe/*.json
  2. 为每组算建议（原地 / 移动 / 新建）
  3. 新建的目录要有归属父级，不能都堆在根目录
  4. 输出 JSON 给 ui.html 用
"""
import argparse
import copy
import json
import hashlib
import os
import stat
import sys
import time
import re
from datetime import datetime
from collections import Counter
from functools import lru_cache
from heapq import nsmallest
from itertools import islice
from pathlib import Path
from types import SimpleNamespace

import name_summary
from unit_index import UnitIndex, StageRecords, member_path
from scan_cache import DirectoryScans
from safety import (SafetyError, assert_no_links, block_kind, is_reparse,
                    key, nested_policy_verdict, normal, read_path_check, within)

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SYSTEM_DIRS = {
    '$recycle.bin', 'system volume information', 'recovery',
    'config.msi', 'windows', 'program files', 'program files (x86)',
    '$windows.~bt', '$windows.~ws', 'perflogs', 'intel', 'amd',
}

# ═══════════════════════════════════════════════════════════
# 归组关系 → 用户能看懂的话
# ═══════════════════════════════════════════════════════════
RELATION_TEXT = {
    'theme':              '同一类东西',
    'multi-version':      '同一作品的不同版本',
    'episode-complement': '同一作品的分集',
    'cross-layer-dup':    '重复的两份',
    'form-cluster':       '来源相同的一批',
}

# ═══════════════════════════════════════════════════════════
# 跨类规则：组名命中关键词 → 该去哪个已有类
# ═══════════════════════════════════════════════════════════
# 跨类映射由规则包提供（rules/default.json 的 categories + mapping）。
# 这里留空——写死的映射必然会带出某个人的分类体系。
CROSS_RULES = []

# 本身就是分类容器的顶层区名字。空集表示"没有任何一个算"——
# 具体名单由规则包的 categoryNodes 提供，不写死在代码里。
CATEGORY_NODE_NAMES = set()


# ═══════════════════════════════════════════════════════════
# 新建分类白名单：只有这些才值得新建，而且指定归属父级
# key = 目录名，value = 父级分类（None 表示放根目录）
# ═══════════════════════════════════════════════════════════
DEFAULT_NEW_CATEGORIES = {
    # 文档类
    '电子书':   {'parent': '文档', 'keys': ['电子书', '小说', 'epub', 'txt全集']},
    '课程':     {'parent': '文档', 'keys': ['课程', '网课', '培训']},
    '教材':     {'parent': '文档', 'keys': ['教材', '教科书', '课本']},
    '字体':     {'parent': '文档', 'keys': ['字体', '字库', 'font']},

    # 系统类
    '刷机':     {'parent': '系统', 'keys': ['刷机', 'ROM', 'TWRP', 'OTA', '救砖']},
    '驱动':     {'parent': '系统', 'keys': ['驱动', 'driver']},
    '系统镜像': {'parent': '系统', 'keys': ['iso', 'gho', 'wim', '系统镜像']},

    # 设计类
    '素材':     {'parent': '设计', 'keys': ['素材', '笔刷', '预设', '模板素材']},
    '字体设计': {'parent': '设计', 'keys': ['字体设计']},

    # 其它
    '壁纸':     {'parent': None, 'keys': ['壁纸', 'wallpaper']},
    '音效':     {'parent': None, 'keys': ['音效', 'sound']},
}
NEW_CATEGORIES = DEFAULT_NEW_CATEGORIES


def load_probes(probe_dir, permit=None, *, markers=(), stages=None):
    stages = stages or StageRecords()
    probes, units, groups = {}, {}, {}
    if not probe_dir.is_dir():
        return probes, units, groups
    for name in sorted(os.listdir(probe_dir)):
        if not name.endswith(".json"):
            continue
        try:
            path = probe_dir / name
            if block_kind(path, markers) or is_reparse(path):
                continue
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or not isinstance(data.get("path"), str):
            continue
        path = data["path"]
        if not path or (permit is not None and not permit(path)):
            continue
        if not name.startswith("dup_"):
            dest = units if name.startswith("units_") else groups if name.startswith("group_") else probes
            stages.add(dest, normal(path), data)
    stages.discard_conflicts(probes, units, groups)
    return probes, units, groups


def unit_num(item):
    v = item.get("units")
    if isinstance(v, list):
        return len(v)
    if isinstance(v, int):
        return v
    if isinstance(item.get("unit_count"), int):
        return item["unit_count"]
    return 0


def group_key(raw_group):
    """Stable fingerprint of a group name and its units (order independent)."""
    if isinstance(raw_group, dict):
        name = str(raw_group.get("name", ""))
        units = raw_group.get("units") or []
    else:
        name, units = str(raw_group or ""), []
    if not isinstance(units, list):
        units = [units]
    canonical = json.dumps([name, sorted(str(x) for x in units)],
                           ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def group_paths(group):
    members = group.get("units")
    if isinstance(members, list):
        for member in members:
            value = member_path(member)
            if value:
                yield value


def visible_groups(root, path, record, protection):
    """Project S3 into safe S4 groups before exposing labels, explanations or IDs."""
    def restriction(value, *, descendants=True):
        candidate = Path(path) / value
        if not within(candidate, root, inclusive=False):
            return "outside"
        if protection is None:
            return None
        return block_kind(candidate, protection.markers, descendants=descendants) or (
            None if nested_policy_verdict(candidate, protection.nested_rules,
                                          descendants=descendants)[0] else "protected")

    rows, withheld, remaining = [], False, []
    for group in record.get("groups") or []:
        if not isinstance(group, dict) or not isinstance(group.get("name"), str):
            continue
        try:
            title_blocked = restriction(group["name"], descendants=False)
        except (OSError, ValueError):
            # A descriptive group title need not be a valid filename.
            title_blocked = False
        try:
            members = [(value, restriction(value)) for value in group_paths(group)]
        except (OSError, ValueError):
            withheld = True
            continue
        blocked = {reason for _, reason in members if reason}
        if title_blocked or blocked:
            withheld = True
            # Never reuse the mixed group's free text, member list or previous answers.
            if not title_blocked and blocked == {"NO_TOUCH"} and not group.get("keep_together"):
                remaining.extend(value for value, reason in members if not reason)
            continue
        rows.append({**group, "origin": "group"})

    for field, origin in (("solo_units", "solo"), ("uncertain", "uncertain")):
        for item in record.get(field) or []:
            value = member_path(item)
            if not value:
                continue
            try:
                if restriction(value):
                    withheld = True
                    continue
            except (OSError, ValueError):
                withheld = True
                continue
            note = (item.get("reason") or item.get("why")) if isinstance(item, dict) else None
            rows.append({"name": Path(value).name, "units": [value], "origin": origin,
                         "why": note or ("待核实" if origin == "uncertain" else "独立单元")})

    if remaining:
        seen = {key(Path(path) / v) for g in rows for v in group_paths(g)}
        for value in remaining:
            ident = key(Path(path) / value)
            if ident not in seen:
                rows.append({"name": Path(value).name, "units": [value], "origin": "uncertain",
                             "why": "原组含受保护成员，请单独复核"})
                seen.add(ident)
    return rows, withheld


def build_nodes(root, probes, units, groups, protection=None, *, index=None):
    index = index or UnitIndex(root, probes, units, groups, protection)
    groups = index.groups
    nodes = []
    for path in sorted(set(probes) | set(units) | set(groups)):
        if not os.path.exists(path):
            continue
        p = probes.get(path) or {}
        u = units.get(path) or {}
        g = groups.get(path) or {}
        visible, withheld = visible_groups(root, path, g, protection)
        if key(path) in index.errors:
            visible, withheld = [], True
        if withheld or index.protected(path):
            p = {"action": p.get("action")}
        group_occurrences = {}
        node = {
            "path": path,
            "id": os.path.normcase(os.path.normpath(path)),
            "name": os.path.basename(path.rstrip(os.sep)),
            "action": p.get("action"),
            "confidence": p.get("confidence"),
            "what": p["actual"].get("what", "") if isinstance(p.get("actual"), dict) else "",
            "unit_why": p.get("unit_why", ""),
            "rename_to": p.get("rename_to"),
            "total_units": u.get("total_units"),
            "groups": [{
                "name": x.get("name", ""),
                "origin": x["origin"],
                "why": x.get("why", ""),
                "relation": x.get("relation", ""),
                "relationText": RELATION_TEXT.get(
                    x.get("relation", ""), x.get("relation", "")),
                "confidence": x.get("confidence", ""),
                "n": unit_num(x),
                "units": x.get("units") if isinstance(x.get("units"), list) else [],
                "keep_together": x.get("keep_together") is True,
                "fingerprint": group_key(x),
            } for x in visible],
            "withheld": withheld,
            "solo_n": sum(x["origin"] == "solo" for x in visible),
            "uncertain_n": sum(x["origin"] == "uncertain" for x in visible),
        }
        for group in node["groups"]:
            evidence = index.evidence(path, group_paths(group))
            group["roundOne"] = evidence
            group["unitIds"] = [item["unitId"] for item in evidence]
            group["unitVersion"] = _digest([item["version"] for item in evidence])
            if any(len(item["members"]) > 1 for item in evidence):
                group["keep_together"] = True
                group["compound"] = True
            if any(item["kind"] == "uncertain" or item.get("boundary") in ("uncertain", "unclear", "ask")
                   for item in evidence):
                group["origin"] = "uncertain"
                group["boundaryPending"] = True
            elif group["origin"] == "solo" and evidence and evidence[0]["kind"] == "whole":
                group["origin"] = "whole"
                group["why"] = p.get("unit_why") or "完整单元"
            fp = group["fingerprint"]
            occurrence = group_occurrences.get(fp, 0)
            group_occurrences[fp] = occurrence + 1
            origin = group["origin"]
            group["id"] = (f"{fp}:{occurrence}" if origin == "group" else
                           f"{origin}:{fp}" + (f":{occurrence}" if occurrence else ""))
        nodes.append(node)
    return nodes


_FAST_COUNT_SKIP = {
    'node_modules', '.git', '.venv', 'venv', '__pycache__', 'site-packages',
    '.hg', '.svn', '$recycle.bin', 'system volume information', '_organize',
}


def count_files(path, limit=20000, permit=None, *, scans=None):
    """粗数文件数，用于判断目录是否有内容（浅层 BFS 早停，避免大盘卡死）。"""
    from collections import deque
    n = 0
    visited = 0
    max_dirs = 24 if limit <= 10 else 400
    max_depth = 2 if limit <= 10 else 4
    queue = deque([(path, 0)])
    while queue and visited < max_dirs:
        cur, depth = queue.popleft()
        visited += 1
        try:
            subdirs = []
            with (scans.open(cur, peek=True) if scans else os.scandir(cur)) as it:
                for idx, e in enumerate(it):
                    if idx >= 400:
                        break
                    if e.is_file(follow_symlinks=False):
                        if permit is not None and not permit(e.path):
                            continue
                        n += 1
                        if n >= limit:
                            return n
                    elif depth < max_depth and e.is_dir(follow_symlinks=False):
                        name = e.name
                        if (name.casefold() in _FAST_COUNT_SKIP or name.startswith(('.', '$'))
                                or is_reparse(e.path)):
                            continue
                        if len(subdirs) < 24:
                            subdirs.append(e.path)
            for sub in subdirs:
                if permit is None or permit(sub):
                    queue.append((sub, depth + 1))
        except OSError:
            continue
    return n


def collect_zones(root, max_depth=3, min_files=1, permit=None,
                  count_limit=20000, max_zones=300, time_budget=4.0, *, nested_rules=(), scans=None, search=None):
    """收集候选去向，最多 3 层（数量与时间双有界，绝不卡死）。

    root 可以是单个路径，也可以是多个根（多盘）：
      collect_zones("G:\\")
      collect_zones(["D:\\", "E:\\", "F:\\"])

    多盘时每个 zone 带 root 字段标明属于哪个盘，
    label 带上盘符前缀避免同名混淆。

    每项：{path, label, depth, files, root}
    """
    scans = scans or DirectoryScans()
    if isinstance(root, (list, tuple)):
        out = []
        seen = set()
        for r in root:
            r = os.path.abspath(str(r))
            if not os.path.isdir(r) or r in seen:
                continue
            seen.add(r)
            for z in collect_zones(r, max_depth, min_files, permit,
                                   count_limit, max_zones, time_budget, nested_rules=nested_rules, scans=scans):
                z["root"] = r
                # 多盘时 label 加盘符前缀，避免同名混淆
                drive = os.path.splitdrive(r)[0] or r.rstrip(os.sep)
                z["label"] = f"{drive}/{z['label']}"
                out.append(z)
        return out

    import time as _time
    deadline = _time.monotonic() + time_budget if time_budget else None
    root = os.path.abspath(str(root))
    zones = []
    from safety import (env_dependency_reason, is_reparse, is_system_root,
                        is_user_profile_root, key, nested_verdict,
                        toolchain_marker_reason)
    is_sys = is_system_root(root)
    eff_limit = min(count_limit, 50) if is_sys else count_limit
    try:
        active_home_key = key(Path.home()) if is_sys else None
    except (OSError, ValueError):
        active_home_key = None

    def limited(reason):
        if search is not None:
            search["truncated"] = True
            if reason not in search["limits"]:
                search["limits"].append(reason)

    def walk(path, label, depth):
        if depth > max_depth or len(zones) >= max_zones:
            return limited("depth" if depth > max_depth else "count")
        if deadline is not None and _time.monotonic() >= deadline:
            return limited("time")
        try:
            with scans.open(path) as listing:
                entries = sorted(listing, key=lambda e: e.name)
        except OSError:
            return limited("read")
        for e in entries:
            if len(zones) >= max_zones or (deadline is not None and _time.monotonic() >= deadline):
                return limited("count" if len(zones) >= max_zones else "time")
            if not e.is_dir(follow_symlinks=False):
                continue
            name = e.name
            low = name.casefold()
            if name.startswith(('_', '.', '$')):
                continue
            if depth == 1 and low in SYSTEM_DIRS:
                continue
            if is_reparse(e.path):
                continue
            try:
                attrs = getattr(e.stat(follow_symlinks=False),
                                'st_file_attributes', 0)
                if attrs & 0x2 or attrs & 0x4:
                    continue
            except OSError:
                continue
            if not nested_verdict(e.path, allow_container=bool(nested_rules), nested_rules=nested_rules)[0]:
                continue
            if permit is not None and not permit(e.path):
                continue
            if env_dependency_reason(e.path, root=root, allow_ancestor=True) or toolchain_marker_reason(e.path):
                continue

            sub_label = f"{label}/{name}" if label else name
            if is_system_root(e.path):
                if depth < max_depth:
                    walk(e.path, sub_label, depth + 1)
                continue
            if is_user_profile_root(e.path):
                # On system drive, only descend into the active user's profile
                if active_home_key is None or key(e.path) == active_home_key:
                    if depth < max_depth:
                        walk(e.path, sub_label, depth + 1)
                continue
            files = count_files(e.path, limit=eff_limit, permit=permit, scans=scans)
            if files >= min_files and (not nested_rules or nested_verdict(e.path, nested_rules=nested_rules)[0]):
                zones.append({
                    "path": e.path,
                    "label": sub_label,
                    "depth": depth,
                    "files": files,
                })
            # 继续下探（有内容才下探，省时间）
            if depth >= max_depth:
                limited("depth")
            elif files > 0:
                walk(e.path, sub_label, depth + 1)
            else:
                limited("empty-sample")

    walk(root, "", 1)
    return zones


def looks_like_category(name):
    """判断子目录名是否像一个分类桶。"""
    # 通用分类词。具体名字由调用方的 zones 决定，这里只判断"像不像分类"
    generic = ['文档', '软件', '安装包', '视频', '音频', '图片', '图像',
               '游戏', '影视', '模型', '课程', '书', '音乐', '素材',
               'document', 'software', 'video', 'audio', 'image', 'picture',
               'game', 'model', 'course', 'book', 'music', 'asset']
    low = name.lower()
    return any(g in low for g in generic)


# ═══════════════════════════════════════════════════════════
# 内容形态检测：先看"里面是什么"，再看"叫什么名字"
#
# 只看名字必然出错——"音源"可能是采样库也可能是成品曲，
# "镜像"可能是系统盘也可能是刷机包。名字是线索，内容才是证据。
# ═══════════════════════════════════════════════════════════

# 安装包特征：这些扩展名说明是"可分发的软件"
INSTALLER_EXT = {".exe", ".msi", ".dmg", ".pkg", ".appx", ".msix",
                 ".deb", ".rpm", ".apk"}
# 归档特征
ARCHIVE_EXT = {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz",
               ".iso", ".wim", ".gho", ".esd"}
# 媒体成品特征
MEDIA_EXT = {".mp4", ".mkv", ".avi", ".mov", ".flv", ".wmv", ".webm",
             ".mp3", ".flac", ".wav", ".aac", ".m4a", ".ogg"}
# 图像特征
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp",
             ".psd", ".tif", ".tiff", ".svg"}
# 代码特征
CODE_EXT = {".py", ".js", ".ts", ".java", ".c", ".cpp", ".cs", ".go",
            ".rs", ".php", ".rb", ".swift", ".kt", ".lua"}
# 文档特征
DOC_EXT = {".doc", ".docx", ".pdf", ".txt", ".md", ".xls", ".xlsx",
           ".ppt", ".pptx", ".odt", ".csv", ".epub", ".mobi"}


SAMPLE_DIR_LIMIT = 128
SAMPLE_ENTRY_LIMIT = 10000
SAMPLE_TIME_LIMIT = 0.75


def shape_file_filter(protection, permit):
    """Cheap extension counts inside guarded folders. Never approves a witness."""
    from safety import env_referenced_paths, is_system_protected_file, nested_verdict

    referenced = {os.path.basename(k).casefold() for _, _, k in env_referenced_paths()}

    @lru_cache(maxsize=1024)
    def has_marks(folder):
        return bool(block_kind(folder, protection.markers, descendants=True))

    def include(path):
        try:
            folder, name = os.path.split(path)
            if (name.casefold() in referenced or has_marks(folder)
                    or os.name == "nt" and ("~" in name or name.rstrip(" .") != name)):
                return permit(path)
            return (name.casefold() not in protection.extra_names and not is_system_protected_file(path)
                    and nested_verdict(path, allow_cache_cleanup=protection.allow_cache_cleanup,
                                       nested_rules=protection.nested_rules, allow_container=True)[0])
        except (OSError, ValueError):
            return False
    return include


def sample_walk(path, permit=None, *, state=None, scans=None, count_file=None):
    """Yield a bounded, permission-pruned walk; report when traversal was cut short."""
    state = state if state is not None else {}
    state["truncated"] = False
    deadline = time.monotonic() + SAMPLE_TIME_LIMIT
    count_file = count_file or permit
    pending = [path]
    visited_dirs = visited_entries = 0
    while pending:
        if visited_dirs >= SAMPLE_DIR_LIMIT or visited_entries >= SAMPLE_ENTRY_LIMIT \
                or time.monotonic() >= deadline:
            state["truncated"] = True
            return
        folder = pending.pop()
        visited_dirs += 1
        files, dirs = [], []
        try:
            with (scans.open(folder) if scans else os.scandir(folder)) as entries:
                for entry in entries:
                    if visited_entries >= SAMPLE_ENTRY_LIMIT or time.monotonic() >= deadline:
                        state["truncated"] = True
                        break
                    visited_entries += 1
                    candidate = entry.path
                    if os.name == 'nt':
                        try:
                            normal(candidate)
                        except (OSError, SafetyError):
                            # Unverifiable contents cannot establish that a folder is empty.
                            state["truncated"] = True
                            continue
                    if entry.is_dir(follow_symlinks=False):
                        if ((permit is None or permit(candidate)) and not is_reparse(candidate)):
                            dirs.append(entry.name)
                    elif entry.is_file(follow_symlinks=False):
                        if count_file is None or count_file(candidate):
                            files.append(entry.name)
        except OSError:
            raise
        dirs.sort()
        files.sort()
        yield folder, files
        if visited_dirs + len(dirs) > SAMPLE_DIR_LIMIT:
            state["truncated"] = True
            dirs = dirs[:max(0, SAMPLE_DIR_LIMIT - visited_dirs)]
        pending.extend(os.path.join(folder, name) for name in reversed(dirs))


def content_shape(path, max_files=2000, *, permit=None, candidates=None, scans=None, count_file=None):
    """看一个目录里装的是什么形态的文件。

    只统计扩展名分布，不读内容。成本低，但足以区分
    "安装包集合"和"成品媒体"这种关键差别。
    """
    ext_count = Counter()
    total = 0
    walk_state = {}
    try:
        for folder, names in sample_walk(path, permit, state=walk_state, scans=scans, count_file=count_file):
            if candidates is not None:
                candidates.extend((name, os.path.join(folder, name)) for name in names)
            for f in nsmallest(max_files - total, names):
                e = os.path.splitext(f)[1].lower()
                ext_count[e] += 1
                total += 1
                if total >= max_files:
                    break
            if total >= max_files:
                walk_state["truncated"] = True
                break
    except OSError:
        return None

    return _shape_counts(ext_count, walk_state)


def _shape_counts(ext_count, walk_state):
    total = sum(ext_count.values())
    if not total:
        return {"total": 0, "dominant": None,
                "kind": "unknown" if walk_state.get("truncated") else "empty",
                **({"truncated": True} if walk_state.get("truncated") else {})}

    top_ext, top_n = ext_count.most_common(1)[0]
    ratio = top_n / total

    def fam(exts):
        return sum(ext_count[e] for e in exts) / total

    shares = {
        "installer": fam(INSTALLER_EXT),
        "archive": fam(ARCHIVE_EXT),
        "media": fam(MEDIA_EXT),
        "image": fam(IMAGE_EXT),
        "code": fam(CODE_EXT),
        "doc": fam(DOC_EXT),
    }
    kind = "mixed"
    if shares["installer"] >= 0.5:
        kind = "installer"      # 主要是可执行安装体
    elif shares["media"] >= 0.6:
        kind = "media"          # 主要是音视频成品
    elif shares["image"] >= 0.6:
        kind = "image"          # 主要是图像
    elif shares["code"] >= 0.5:
        kind = "code"           # 主要是源码
    elif shares["archive"] >= 0.5:
        kind = "archive"        # 主要是压缩包
    elif shares["doc"] >= 0.5:
        kind = "document"       # 主要是文档

    return {
        "total": total,
        "dominant": top_ext,
        "ratio": round(ratio, 2),
        "shares": {k: round(v, 2) for k, v in shares.items() if v > 0},
        "kind": kind,
        **({"truncated": True} if walk_state.get("truncated") else {}),
    }


# ═══════════════════════════════════════════════════════════
# 新类别发现：规则包不可能穷举所有类型
#
# 遇到匹配不上的组时，不该直接放弃（fallback 到"保持原位"）。
# 而是看这批东西有没有共同特征，能不能提出候选类别。
#
# 判据（与最小单元规则一致）：
#   ≥2 个组共享同一特征  → 值得建类
#   只 1 个组           → 不建，标 uncertain
# ═══════════════════════════════════════════════════════════

# 从组名里提取"类别词根"的常见后缀（去掉这些后剩下的就是名词）
_GENERIC_SUFFIX = [
    "合集", "集合", "打包", "整包", "系列", "文件", "目录", "资源",
    "资料", "内容", "相关", "备份", "存档",
]


def name_stem(group_name):
    """从组名提取类别词根。

    顺序很重要：**先删编号，再切分**。
    反过来会把 "RJ123456 某作" 的空格前半段 "RJ123456" 当成词根，
    把真正的名字切掉。

    "VOCALOID 编辑器与声库" → "VOCALOID"
    "编程课程合集"          → "编程课程"
    "4K 壁纸打包"           → "4K 壁纸"
    "RJ123456 某作"         → "某作"
    """
    import re as _re

    s = (group_name or "").strip()

    # ① 先去括号内容
    s = _re.sub(r"[（(【\[].*?[)）】\]]", "", s)

    # ② 删编号——必须在切分之前
    #    RJ 号整段删，不能留 "RJ" 残渣
    s = _re.sub(r"\bRJ\s*\d{6,8}\b", " ", s, flags=_re.I)
    #    其它整段编号（纯数字串）
    s = _re.sub(r"\b\d{4,}\b", " ", s)
    s = _re.sub(r"\s{2,}", " ", s).strip()

    # ③ 按"与 / 和 / 及"切主次，取主词
    for sep in ("与", "和", "及", "/", "、"):
        if sep in s:
            head = s.split(sep)[0].strip()
            if len(head) >= 2:
                s = head
                break

    # ④ 空格分隔：只有前半段本身像词根时才切
    #    "VOCALOID 编辑器" → VOCALOID 是完整词 → 切
    #    "4K 壁纸"         → 4K 是规格不是词根 → 不切
    if " " in s:
        head = s.split(" ")[0].strip()
        is_word = (
            any("\u4e00" <= ch <= "\u9fff" for ch in head)
            or (head.isascii() and head.isalpha() and len(head) >= 3)
            or (head.isascii() and head[0].isupper() and len(head) >= 3)
        )
        # 纯数字/规格不算词根
        if head and not head.replace(".", "").isdigit() and is_word:
            s = head

    # ⑤ 去通用后缀（可能连续出现）
    changed = True
    while changed:
        changed = False
        for suf in _GENERIC_SUFFIX:
            if s.endswith(suf) and len(s) > len(suf):
                s = s[: -len(suf)].strip()
                changed = True

    # ⑥ 去尾部版本号
    s = _re.sub(r"[\s\-_]*v?[\d\.]+[a-zA-Z]?$", "", s, flags=_re.I).strip()
    s = s.strip(" \t-_·,，")

    has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in s)
    if not has_cjk and len(s) < 2:
        return ""
    return s

def propose_new_categories(unmatched, min_groups=2):
    """从匹配不上的组里找新类别候选。

    两种聚类依据，任一成立就提议：
      ① 词根相同     "VOCALOID 声库" / "VOCALOID 编辑器" → 词根都是 VOCALOID
      ② 形态相同     "声库A" / "声库B" 都装 exe，形态一致且数量够

    只 1 组的不提议——单个孤件不足以证明"这是一类东西"。

    unmatched: [(组名, 内容形态)] 的列表
    返回: {候选名: {count, kinds, members, basis}}
    """
    from collections import defaultdict

    # ① 按词根聚
    by_stem = defaultdict(lambda: {"count": 0, "kinds": set(), "members": []})
    for name, kind in unmatched:
        stem = name_stem(name)
        if not stem or len(stem) < 2:
            continue
        if stem.isdigit():
            continue
        b = by_stem[stem]
        b["count"] += 1
        if kind:
            b["kinds"].add(kind)
        b["members"].append(name)

    out = {}
    for stem, info in by_stem.items():
        if info["count"] >= min_groups:
            out[stem] = {
                "count": info["count"],
                "kinds": sorted(info["kinds"]),
                "members": info["members"][:10],
                "basis": "词根相同",
            }

    # ② 若词根聚类没结果，退而按"形态 + 同类词"聚
    if not out:
        by_kind = defaultdict(list)
        for name, kind in unmatched:
            if kind:
                by_kind[kind].append(name)
        for kind, names in by_kind.items():
            if len(names) >= min_groups:
                # 用最长公共前缀当候选名
                common = _common_prefix(names)
                label = common if len(common) >= 2 else f"{kind}类"
                out[label] = {
                    "count": len(names),
                    "kinds": [kind],
                    "members": names[:10],
                    "basis": f"形态一致（{kind}）",
                }

    return out


def _common_prefix(names):
    """取一组名字的最长公共前缀（去标点后）。"""
    import re as _re
    if not names:
        return ""
    cleaned = [_re.sub(r"[\s\-_·,，]", "", n) for n in names]
    if len(cleaned) < 2:
        return cleaned[0] if cleaned else ""
    prefix = cleaned[0]
    for n in cleaned[1:]:
        i = 0
        while i < len(prefix) and i < len(n) and prefix[i] == n[i]:
            i += 1
        prefix = prefix[:i]
    # 单字前缀也保留——"A" 是有效线索，调用方可自行决定是否采用
    return prefix


# ═══════════════════════════════════════════════════════════
# AI 判断环节：代码做不了的语义决策
#
# 代码能算扩展名分布、能提词根、能匹配规则包，
# 但"这个组到底是什么东西""该叫什么名字"必须由 AI 判断。
# 这里只负责把需要 AI 判断的挑出来，并把事实准备齐。
# ═══════════════════════════════════════════════════════════

# 什么情况必须交给 AI
AI_TRIGGERS = {
    "no_rule_match":   "规则包匹配不上",
    "shape_conflict":  "内容形态与目标类别冲突",
    "need_naming":     "候选类别需要命名",
    "cross_bucket":    "同系列跨桶",
    "ambiguous":       "存在多个可能的分类或去向",
    "uncertain":       "归组时仍有疑问",
    "incomplete":      "证据不完整或成员形态不同",
}
AI_SAMPLE_LIMIT = 8
MAX_OBSERVATION_WITNESSES = name_summary.MAX_PATHS + 2 * AI_SAMPLE_LIMIT + 1


def needs_ai(suggest, shape=None):
    """这一组的建议，需不需要 AI 来判断？

    仅用于筛选疑难项。普通去向仍由宿主判断。
    """
    if suggest.get("userDecision"):
        return None
    if suggest.get("trigger"):
        return suggest["trigger"]
    if suggest.get("unmatched"):
        return "no_rule_match"
    if suggest.get("needsCheck"):
        # needsCheck 为真就是代码对结论没把握，必须交人/AI
        # 有 evidence 说明是形态与名字的矛盾
        if suggest.get("evidence"):
            return "shape_conflict"
        return "need_naming"

    if suggest["mode"] == "keep":
        if suggest.get("settled"):
            return None
        if shape and shape.get("kind") not in (None, "mixed", "empty"):
            # 形态明确但没定去向 → 需要判断这是什么
            return "no_rule_match"
        return None

    return None


def build_ai_question(group_name, node_name, node_path, suggest,
                      shape=None, sample_files=None, trigger=None):
    """构造一个 AI 判断请求。只放事实，不放判断。"""
    return {
        "group": group_name,
        "parent": node_name,
        "path": node_path,
        "shape": shape or {},
        "sampleFiles": (sample_files or [])[:AI_SAMPLE_LIMIT],
        "suggestion": {
            "mode": suggest.get("mode"),
            "target": suggest.get("targetLabel") or suggest.get("newName"),
            "reason": suggest.get("reason"),
            "evidence": suggest.get("evidence") or [],
        },
        "question": _ai_question_text(suggest, shape, trigger),
        "requiredOutput": {
            "tier": _question_tier(suggest),
            "tierGuide": {
                "direct": "结构信号即证据 → 一句话结论 + evidence 即可",
                "verify": "名字有歧义或内容不明 → 写 hypothesis + method/findings",
                "full": "涉及边界/合并/名实冲突 → 猜想 + 验证 + 确认，缺一不可",
            },
            "flow": "猜想 → 验证 → 确认",
            "fields": {
                "mode": "keep 保留、move 移动、new 建议新建或 uncertain 暂缓。类别不代表动作。",
                "target": "move 时填唯一的目标路径或标签",
                "newName": "new 时填根目录下的新分类名称",
                "hypothesis": "最初认为这是什么（写完再去验）",
                "verification": {
                    "method": "怎么查的：先本地（类型分布/文件头/条目表），"
                              "不行才联网",
                    "findings": "查到什么，支持还是推翻猜测",
                    "disproved": "推翻过什么假设",
                },
                "confirmation": {
                    "holds": "true/false——你的判断站得住吗",
                    "confidence": "high/medium/low",
                    "why": "为什么确认",
                    "residualRisk": "还剩什么不确定",
                },
            },
            "note": "code 只检查该级别的字段有没有给全，不检查写得够不够。",
        },
    }


def _ai_question_text(suggest, shape=None, trigger=None):
    if trigger in ("ambiguous", "uncertain", "incomplete"):
        return AI_TRIGGERS[trigger] + "。请核对整组用途和候选去向，证据不足时选择 uncertain。"
    if trigger == "need_naming":
        target = (suggest.get("target") or suggest.get("newName")
                  or suggest.get("targetLabel") or "这个类别")
        return (f"建议新建「{target}」，但这个名字合适吗？"
                f"或者该并进已有的某一类？")
    if trigger == "shape_conflict":
        return ("名字指向的类别和文件内容对不上。"
                "该信内容还是名字？内容是对的，该归到哪一类？")
    if trigger == "no_rule_match":
        kind = (shape or {}).get("kind", "未知")
        return (f"规则包中没有匹配项，但内容是 {kind}。"
                f"这些是什么？该归到哪一类？")
    if suggest.get("mode") == "keep":
        return "这些文件是什么？该归到哪一类？还是保持原位？"
    if suggest.get("needsCheck"):
        return "这个归类对吗？不确定的话该归到哪？"
    return "这个归类对吗？不确定的话该归到哪？"


def observe_path(path, root):
    """Capture lightweight identity for a path already cleared by protection."""
    try:
        info = os.stat(path, follow_symlinks=False)
    except (OSError, ValueError):
        return None
    if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
        return None
    return (os.path.relpath(path, root), info.st_mode, info.st_dev, info.st_ino,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _representative_sample_indices(names, limit):
    """Prefer one example per filename family, then endpoints of numeric series."""
    if limit <= 0:
        return []
    families = {}
    for index, name in sorted(enumerate(names), key=lambda pair: pair[1].casefold()):
        signature = re.sub(r"\d+", "#", name.casefold())
        families.setdefault(signature, []).append(index)
    choices = []
    for indices in families.values():
        if len(indices) == 1:
            picks = indices
        elif len(indices) == 2:
            picks = [indices[0], indices[-1]]
        else:
            picks = [indices[0], indices[len(indices) // 2], indices[-1]]
        choices.append(picks)
    selected = []
    for round_index in range(3):
        for picks in choices:
            if round_index < len(picks):
                selected.append(picks[round_index])
                if len(selected) >= limit:
                    return selected
    return selected


def observe_sample_files(directory, root, *, permit=None, limit=AI_SAMPLE_LIMIT, candidates=None, scans=None):
    """Read bounded file metadata from representative names in the visible sample."""
    if candidates is None:
        candidates = []
        if directory:
            try:
                for folder, names in sample_walk(directory, permit, scans=scans):
                    candidates.extend((name, os.path.join(folder, name)) for name in names)
            except OSError:
                pass
    selected = _representative_sample_indices([name for name, _ in candidates], limit)
    samples = []
    for index in selected:
        path = candidates[index][1]
        if permit is not None and not permit(path):
            continue
        evidence = observe_path(path, root)
        if evidence and stat.S_ISREG(evidence[1]):
            samples.append(evidence)
    return samples


def placement_status(group, record, *, current, user_choice=False):
    """Describe a saved decision for display. Never infer a destination or authorize a move."""
    unresolved = "boundary" if group.get("origin") == "uncertain" else "pending"
    if user_choice:
        return "user"
    if record.get("conflictingAnswers"):
        return "conflict"
    suggestion = record.get("suggest") or {}
    answer = suggestion.get("aiJudgement")
    if not isinstance(answer, dict):
        return unresolved
    if not current or answer.get("unitIds") != group.get("unitIds"):
        return "stale"
    if record.get("reviewQuestion") and answer.get("deferred") and not group.get("boundaryPending"):
        return "user"
    placement = answer.get("placement")
    confirmation = answer.get("confirmation")
    if (not isinstance(placement, dict) or not isinstance(confirmation, dict)
            or confirmation.get("holds") is not True or confirmation.get("confidence") == "low"
            or suggestion.get("needsCheck") or suggestion.get("placementPending")
            or suggestion.get("userDecision") or not group.get("unitIds")
            or placement.get("mode") not in ("move", "new", "keep")
            or any(placement.get(k) != suggestion.get(k) for k in ("mode", "target", "newName", "newParent"))):
        return unresolved
    if unresolved == "boundary" and placement["mode"] != "keep":
        return unresolved
    return "verified"


def observation_is_current(record, root, permit):
    """Check the bounded filesystem witnesses of an already applied AI answer."""
    observation_id = record.get("observationId")
    suggestion = record.get("suggest")
    answer = suggestion.get("aiJudgement") if isinstance(suggestion, dict) else None
    witnesses = record.get("observationWitnesses")
    if (not isinstance(observation_id, str) or not observation_id or not isinstance(answer, dict)
            or answer.get("observationId") != observation_id
            or not isinstance(witnesses, list) or not 1 <= len(witnesses) <= MAX_OBSERVATION_WITNESSES):
        return False
    for item in witnesses:
        if not isinstance(item, (list, tuple)) or len(item) != 7 or not isinstance(item[0], str):
            return False
        relative = Path(item[0])
        if relative.anchor or not relative.parts or ".." in relative.parts:
            return False
        path = str(Path(root) / relative)
        if not permit(path) or observe_path(path, root) != tuple(item):
            return False
    return True


# 内容形态 → 该去哪个语义类别（优先级高于名字匹配）
SHAPE_TO_CATEGORY = {
    "media":     "media_pending",      # 需要按名字细分（视频/音乐）
    "image":     "image_pending",
    "code":      "code",
    "document":  "book",
    "installer": "software_installer",
    "archive":   None,                 # 压缩包看不出内容，不判断
    "mixed":     None,
    "empty":     None,
}
MODEL_EXTENSIONS = {".safetensors", ".gguf", ".ckpt"}


def placement_review(group_name, *, keep_together=False, member_paths=()):
    """Keep specialized placements out of default moves and AI approvals."""
    name = (group_name or "").casefold()
    if keep_together or ("声库" in name and any(word in name for word in ("编辑器", "安装器", "安装包"))):
        category = "voice_synth" if "声库" in name else None
        return {"mode": "keep", "needsCheck": True, "userDecision": True, "keepTogether": True,
                "category": category,
                "reason": ("存在强依赖，保留完整单元，去向由用户决定" if keep_together
                           else "疑似强依赖，核实组件关系前保持原位")}
    if name.strip() == "comfyui" or ("comfyui" in name and any(
            word in name for word in ("运行环境", "便携包", "解压即用", "整合包"))):
        category = "comfy_runtime"
    elif (any(word in name for word in ("语音合成与转换工具链", "语音合成工具", "语音转换工具", "语音合成软件"))
          or ("语音合成" in name and "转换" in name
              and any(word in name for word in ("工具", "svc", "vits", "moegoe", "uvr5")))):
        category = "voice_toolchain"
    else:
        category = None
    if category:
        return {"mode": "keep", "needsCheck": True, "userDecision": True, "category": category,
                "reason": "专用功能目录默认保留原位，去向由用户决定"}
    model_name = re.search(r"\b(?:lora|checkpoint|safetensors|gguf)\b|ai\s*模型", name)
    if (any(Path(path).suffix.casefold() in MODEL_EXTENSIONS for path in member_paths)
            or (model_name and not re.search(r"教程|入门|课程|使用说明|笔记", name))):
        return {"mode": "keep", "needsCheck": True, "userDecision": True, "category": "ai_model",
                "reason": "保留模型现位置，核实应用配置中的模型路径后由用户决定"}
    return None


def _zone_choices(group_name, zones, decision_rules):
    # Keep every applicable rule. A candidate's size cannot establish ownership.
    matched = []
    for rule in decision_rules.CROSS_RULES:
        hits = {k for k in rule["keys"] if k in group_name}
        if hits:
            matched.append((rule, hits))
    choices = {}
    for rule, hits in matched:
        for preference, dest in enumerate(rule["to"]):
            for zone in zones:
                if dest.casefold() not in zone["label"].casefold():
                    continue
                # Prefer exact configured names over incidental substring matches.
                rank = (len(hits), int(dest.casefold() == zone["label"].casefold()), -preference)
                old = choices.get(zone["path"])
                if old is None or rank > old[0]:
                    choices[zone["path"]] = (rank, rule, zone)
    return matched, choices


def suggest_group(group_name, node_name, zones, node_path=None,
                  group_path=None, *, permit=None, shape=None, decision_rules=None,
                  keep_together=False, member_paths=()):
    """Rank candidate destinations and route competing or incomplete evidence to review."""
    review = placement_review(group_name, keep_together=keep_together, member_paths=member_paths)
    if review:
        return review
    decision_rules = decision_rules if decision_rules is not None else sys.modules[__name__]
    evidence = []

    # ① 内容形态：这是最硬的证据
    if shape is None and group_path and os.path.isdir(group_path):
        shape = content_shape(group_path, permit=permit)
    if shape and shape.get("kind") not in (None, "mixed", "empty", "unknown"):
        evidence.append(f"内容以 {shape['kind']} 为主"
                        f"（{shape.get('dominant')} 占 {shape.get('ratio', 0):.0%}）")
    if shape and shape.get("truncated"):
        evidence.append("已达目录采样上限，内容形态仅代表已查看项")

    matched, choices = _zone_choices(group_name, zones, decision_rules)
    if choices:
        ranked = sorted(choices.values(), key=lambda item: item[2]["label"].casefold())
        ranked.sort(key=lambda item: item[0], reverse=True)
        rank, rule, zone = ranked[0]
        labels = [item[2]["label"] for item in ranked]
        candidate_info = {"candidates": labels[:12], "candidateCount": len(labels),
                          "matchedKeys": sorted(set().union(*(hits for _, hits in matched)))}
        competing = len(ranked) > 1 or len(matched) > 1
        same_container = (node_path and is_category_node(node_name, decision_rules.CATEGORY_NODE_NAMES))
        if ((len(ranked) > 1 and rank == ranked[1][0]) or same_container
                or (node_name and node_name in group_name)):
            same = bool(node_path and key(zone["path"]) == key(node_path) and not competing)
            return {"mode": "keep", "needsCheck": not same, "evidence": evidence,
                    "reason": "位于匹配的分类目录" if same else "当前归属或候选去向需要核实",
                    **({"settled": True} if same else {"trigger": "ambiguous"}), **candidate_info}

        # 名字命中了，但如果内容形态与目标类别冲突，必须标出待确认
        #
        # 冲突的定义：目标是"成品"类，但内容是"工具"类（或反之）。
        # 判断靠目标类别的性质，不靠具体词表——
        # 词表会漏，"歌声合成"这种既含工具又含产物的名字必然踩坑。
        conflict = False
        if shape:
            kind = shape["kind"]
            targets_text = " ".join(str(t) for t in rule["to"]).lower()

            def has_any(words):
                return any(w.lower() in targets_text for w in words)

            # 成品类目标的特征词
            PRODUCT_WORDS = (
                "音乐", "歌曲", "影视", "视频", "电影", "图像", "图片",
                "漫画", "书", "文档", "曲", "music", "video", "movie",
                "image", "comic", "book", "document", "photo")
            # 工具类目标的特征词
            TOOL_WORDS = (
                "安装包", "工具", "软件", "程序", "代码", "驱动", "镜像",
                "模板", "字体", "模型", "installer", "tool", "software",
                "code", "driver", "template", "model")

            if kind == "installer" and has_any(PRODUCT_WORDS):
                conflict = True
                evidence.append(
                    "内容以安装包为主，但目标类别是成品类——可能是工具/素材")
            elif kind == "media" and has_any(TOOL_WORDS):
                conflict = True
                evidence.append(
                    "内容是成品媒体，但目标类别是工具类——可能名字有歧义")
            elif kind == "code" and has_any(PRODUCT_WORDS):
                conflict = True
                evidence.append("内容是源码，但目标类别是成品类")

        return {"mode": "move", "target": zone["path"], "targetLabel": zone["label"],
                "reason": "多个关键词规则命中，需核实" if competing else "命中分类关键词",
                "needsCheck": conflict or competing, "evidence": evidence, **candidate_info,
                **({"trigger": "ambiguous"} if competing else {})}

    if matched:
        for cat, info in decision_rules.NEW_CATEGORIES.items():
            if any(k in group_name for k in info["keys"]):
                return {"mode": "new", "newName": cat, "newParent": info["parent"],
                        "reason": "当前候选范围内未找到匹配分类", "trigger": "need_naming",
                        "needsCheck": True, "evidence": evidence}

    # ④ 没有名字线索，但内容形态明确 → 按形态给建议
    if shape and shape["kind"] not in (None, "mixed", "empty"):
        hint = SHAPE_TO_CATEGORY.get(shape["kind"])
        if hint and hint in decision_rules.NEW_CATEGORIES:
            info = decision_rules.NEW_CATEGORIES[hint]
            return {"mode": "new", "newName": hint,
                    "newParent": info["parent"],
                    "reason": f"内容形态是 {shape['kind']}，但名字无线索", "trigger": "need_naming",
                    "needsCheck": True,
                    "evidence": evidence}

    return {"mode": "keep",
            "reason": "尚未确认内容用途或去向，暂留原位",
            "needsCheck": True, "evidence": evidence, "unmatched": True}



def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class DecisionContext:
    """Bind a review to its policy, group metadata and every relevant destination."""

    def __init__(self, zones, rule_state, setup, protection):
        self.protection = protection
        self.zones = zones
        self.rules = rule_state
        self.policy = _digest({
            "rules": rule_state.CROSS_RULES, "new": rule_state.NEW_CATEGORIES,
            "containers": sorted(rule_state.CATEGORY_NODE_NAMES), "setup": setup,
            "nested": [(item.parent, item.exceptions) for item in protection.nested_rules],
            "excluded": sorted(protection.extra_names),
            "markers": sorted((m["kind"], str(m["path"])) for m in protection.markers),
        })
        self.full = self._scope(zones)

    def _scope(self, zones):
        return _digest([self.policy, sorted((z["label"], z["path"]) for z in zones)])

    def group_scope(self, group):
        _, choices = _zone_choices(group["name"], self.zones, self.rules)
        # Without a rule-selected set any newly discovered folder may be relevant.
        scope = self._scope(item[2] for item in choices.values()) if choices else self.full
        return _digest([scope, group.get("origin"), group.get("why"),
                        group.get("relation"), group.get("keep_together"), group.get("unitVersion")]), choices

    def accepts(self, snapshot, record, group):
        scope, choices = self.group_scope(group)
        if record.get("contextId") != scope:
            return False
        if snapshot.get("contextId") == self.full:
            return True
        # Custom placements outside the rule-selected set and proposed new
        # directories still depend on the full catalog.
        suggestion = record.get("suggest")
        if not isinstance(suggestion, dict):
            return False
        mode = suggestion.get("mode")
        target = suggestion.get("target")
        return mode == "keep" or (mode == "move" and isinstance(target, str) and target in choices)


def decision_context(zones, rule_state, setup, protection):
    return DecisionContext(zones, rule_state, setup, protection).full


def recommend(node, group, zones, rule_state, permit, *, scans=None, count_file=None):
    """Use one order-independent sample for routing in S4 and in the workbench."""
    members = sorted({os.path.join(node["path"], m) for m in group_paths(group)})
    review = placement_review(group["name"], keep_together=group.get("keep_together"),
                              member_paths=members)
    if review:
        return review, None, None, []

    candidates, kinds, counts = [], set(), Counter()
    limited = len(members) > name_summary.MAX_PATHS
    subset = members[:name_summary.MAX_PATHS]
    budget = 2000 // max(1, len(subset))
    first_dir = None
    deadline = time.monotonic() + SAMPLE_TIME_LIMIT
    for member in subset:
        if time.monotonic() >= deadline or not permit(member):
            limited = True
            continue
        if os.path.isdir(member):
            first_dir = first_dir or member
            files = []
            shape = content_shape(member, max_files=budget, permit=permit, candidates=files, scans=scans,
                                  count_file=count_file)
            if not shape:
                limited = True
                continue
            limited |= bool(shape.get("truncated"))
            kinds.add(shape["kind"])
            files = files[:budget]
            candidates.extend(files)
            counts.update(os.path.splitext(name)[1].lower() for name, _ in files)
        elif os.path.isfile(member):
            ext = os.path.splitext(member)[1].lower()
            counts[ext] += 1
            kinds.add(_shape_counts(Counter([ext]), {})["kind"])
        else:
            limited = True
    shape = _shape_counts(counts, {"truncated": limited}) if members else None
    if shape and len(kinds) > 1:
        shape["memberKinds"] = sorted(kinds)
        shape["kind"] = "mixed"
    suggestion = suggest_group(group["name"], node["name"], zones, node["path"],
                               shape=shape, decision_rules=rule_state)
    if any(Path(name).suffix.casefold() in MODEL_EXTENSIONS for name, _ in candidates):
        review = placement_review(group["name"], member_paths=(name for name, _ in candidates))
        return review, shape, first_dir, candidates
    if group.get("origin") == "uncertain" or limited or len(kinds) > 1:
        trigger = "uncertain" if group.get("origin") == "uncertain" else "incomplete"
        suggestion.update(mode="keep", needsCheck=True, trigger=trigger, reason=AI_TRIGGERS[trigger])
        for field in ("target", "targetLabel", "newName", "newParent"):
            suggestion.pop(field, None)
    return suggestion, shape, first_dir, candidates


def _boot_rules(root, *, decision_rules=None, quiet=False):
    """按当前整理根目录加载规则，只应用 decisions 的规则常量。"""
    import rules as rules_mod

    data = rules_mod.load_for_root(root)
    decision_rules = decision_rules if decision_rules is not None else sys.modules[__name__]
    changed = rules_mod.apply_to(data, decisions_mod=decision_rules)
    if changed and not quiet:
        print(f"规则包 v{data.get('version')} 已生效: "
              f"{len(changed)} 组常量", file=sys.stderr)
    return data


def new_decision_rules():
    return SimpleNamespace(CROSS_RULES=[], CATEGORY_NODE_NAMES=set(),
                           NEW_CATEGORIES=DEFAULT_NEW_CATEGORIES)


def is_category_node(name, category_nodes=None):
    """这个顶层区本身就是一个分类容器吗？

    容器内部的组不需要再移动——它们已经在正确的位置了。
    名单由规则包的 categoryNodes 提供；这里留空表示"全都不算"，
    宁可多问一次，也不凭猜测把容器内的组搬走。
    """
    if not name:
        return False
    low = name.casefold()
    nodes = CATEGORY_NODE_NAMES if category_nodes is None else category_nodes
    return any(low == c.casefold() for c in nodes)


# ═══════════════════════════════════════════════════════════
# 验证分级：不是每个判断都值得写完整三步
#
#   direct   结构信号本身即证据 → 一句话结论就够
#   verify   名字有歧义、内容要看才明白 → 写验证，一行够
#   full     涉及边界、合并、名实冲突 → 必须三步
# ═══════════════════════════════════════════════════════════

# 这些信号命中的，本身就是证据，不需要额外验证
DIRECT_SIGNALS = {
    "unity-layout", "vm-layout", "engine-payload", "save-binding",
    "bin-plus-data", "volume-parts",
}


def verification_tier(group, suggest, shape=None, evidence=None):
    """判断这一组需要什么级别的验证。

    返回 'direct' / 'verify' / 'full'
    """
    ev = evidence or (suggest.get("evidence") or [])
    ev_text = " ".join(str(e) for e in ev)

    # 涉及边界、合并或冲突时，结构信号不能降低验证要求。
    mode = suggest.get("mode")
    if mode in ("split", "merge"):
        return "full"
    # 形态与名字冲突
    if suggest.get("needsCheck"):
        return "full"
    # 候选类别命名（涉及新建，判断影响面大）
    if mode == "new":
        return "full"

    for sig in DIRECT_SIGNALS:
        if sig in ev_text:
            return "direct"

    # ③ 其余：名字有歧义或内容不明 → 要验
    if shape and shape.get("kind") in ("mixed", "empty"):
        return "verify"
    if ev_text and ("installer" in ev_text or "media" in ev_text
                    or "code" in ev_text):
        return "verify"

    return "verify"


def load_policy_mapping(root):
    """读 policy.json 里的 mapping 和 setup，覆盖规则包的空映射。

    规则包的 mapping 默认全 null——那是通用模板。
    具体的"类型 → 你盘上叫什么"由 policy.json 决定，
    也就是 S0 前置确认的产物。

    没有 policy.json 时返回空 dict，不报错。
    """
    import json as _json
    from safety import organize_dir

    p = organize_dir(root) / "policy.json"
    if not p.is_file():
        return {}, {}

    try:
        data = _json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}, {}

    mapping = {
        k: v for k, v in (data.get("mapping") or {}).items()
        if not k.startswith("_") and isinstance(v, str) and v.strip()
    }
    setup = data.get("setup")
    return mapping, setup if isinstance(setup, dict) else {}


# 语义类别 id → 该类别包含哪些关键词（与 rules/default.json 的 categories 对应）
CATEGORY_KEYS = {
    "video_series": ["番剧", "动画", "动漫", "TV版", "OVA"],
    "video_movie": ["电影", "影片", "剧集", "短剧", "纪录片"],
    "video_clip": ["MV", "录屏", "鬼畜", "整活", "搬运", "混剪"],
    "video_course": ["课程", "教程", "网课", "科普", "讲座", "公开课"],
    "adult_audio": ["ASMR", "音声", "同人音声"],
    "adult_game": ["galgame", "成人", "R18", "18禁"],
    "adult_image": ["同人志", "CG集", "图包", "画集"],
    "software_installer": ["安装包", "破解", "插件", "绿色版", "便携版"],
    "system_image": ["镜像", "ISO", "GHO", "WIM"],
    "install_tool": ["刷机", "装机", "驱动", "PE", "TWRP", "ROM", "救砖"],
    "ai_model": ["模型", "工作流", "词库", "LoRA", "embedding"],
    "comfy_runtime": ["ComfyUI 运行环境", "ComfyUI解压即用"],
    "game": ["游戏", "Minecraft", "存档"],
    "book": ["电子书", "小说", "epub", "教材", "教科书"],
    "comic": ["漫画", "连载", "单行本"],
    "music": ["BGM", "歌曲", "专辑", "混音", "翻唱", "OST"],
    "voice_synth": ["VOCALOID", "声库", "音源", "歌声合成", "UTAU", "CeVIO"],
    "voice_toolchain": ["语音合成与转换工具链", "语音合成工具", "语音转换", "语音合成软件", "变声器"],
    "document": ["文档", "简历", "合同", "表格", "报告"],
    "code": ["源码", "工程", "脚本"],
    "backup": ["备份", "还原点", "快照"],
    "design_asset": ["素材", "笔刷", "预设"],
    "template_font": ["模板", "字体", "字库"],
}


def apply_policy_mapping(mapping, *, decision_rules=None):
    """把 policy 的 mapping 应用到模块状态。

    mapping 的键是语义类别 id（video_movie / voice_synth 等），
    值是该类别在用户盘上实际的目录名。

    做法：按 CATEGORY_KEYS 找到对应关键词，把 CROSS_RULES 里
    命中这些关键词的规则的 to 改成 policy 给的名字。
    """
    if not mapping:
        return 0

    decision_rules = decision_rules if decision_rules is not None else sys.modules[__name__]
    changed = 0
    for cat, name in mapping.items():
        keys = CATEGORY_KEYS.get(cat)
        if not keys:
            continue
        # 找命中这些关键词的规则，改它的 to
        for rule in decision_rules.CROSS_RULES:
            rk = rule.get("keys") or []
            if rule.get("category") == cat or ("category" not in rule and any(k in keys for k in rk)):
                # 覆盖，不是追加——mapping 是权威
                rule["to"] = [name]
                changed += 1
                break
        else:
            # 规则里没有这个类别 → 新建一条
            decision_rules.CROSS_RULES.append({"category": cat, "keys": list(keys), "to": [name]})
            changed += 1

    # 有具体名字的都是分类容器
    nodes = {v for v in mapping.values() if v}
    if nodes:
        decision_rules.CATEGORY_NODE_NAMES.update(nodes)

    return changed

def _question_tier(suggest):
    """这一组该走哪一级验证。"""
    return verification_tier(None, suggest)


ANSWER_ID_FIELDS = ("nodeId", "groupId", "observationId")


def exact_zone(target, root, protection=None):
    """Resolve a nominated absolute directory independently of the bounded catalog."""
    if not root or not isinstance(target, str) or not os.path.isabs(target):
        return None
    from executor import Journal, guard
    try:
        protection = protection or Journal(root, allow_system_drive=True).protection(include_skips=True)
        path = guard(target, root, protection)
        relative = Path(path).relative_to(root)
        if (not os.path.isdir(path) or block_kind(path, protection.markers, descendants=True)
                or not nested_policy_verdict(path, protection.nested_rules, descendants=True)[0]
                or relative.parts[0].casefold() in SYSTEM_DIRS):
            return None
        current = Path(root)
        for part in relative.parts:
            current /= part
            if part.startswith(("_", ".", "$")) or getattr(current.stat(), "st_file_attributes", 0) & 6:
                return None
            guard(current, root, protection, allow_container=True)
        return dict(path=path, label=relative.as_posix(), depth=len(relative.parts), files=0, exact=True)
    except (OSError, ValueError):
        return None


def _answer_placement(answer, zones, label, *, bound, root, protection=None):
    """Resolve an explicitly requested operation without touching the current suggestion."""
    placement = answer.get("placement", {})
    if not isinstance(placement, dict):
        return None, "去向格式无效"
    mode = placement.get("action", answer.get("mode"))
    target = placement.get("target", answer.get("target"))
    new_name = placement.get("newName", answer.get("newName"))
    if any(k in placement and old in answer and placement[k] != answer[old]
           for k, old in (("action", "mode"), ("target", "target"), ("newName", "newName"))):
        return None, "回答中存在冲突的去向"
    if placement.get("newParent") or answer.get("newParent"):
        return None, "新目录的父级须另行确认"
    if mode is None and target is not None:
        mode = "move"
    if mode is None and not bound and label and any(z["label"] == label for z in zones):
        # Compatibility for the original parent/group API. CLI legacy answers are review-only.
        mode, target = "move", label
    if mode is None and new_name is None:
        if "mode" in answer or "placement" in answer:
            return None, "缺少有效的去向动作"
        return None, None
    if mode in ("uncertain", "defer"):
        return None, "回答要求暂缓决定"
    if mode == "keep" and target is None and new_name is None:
        return {"mode": "keep"}, None
    if mode == "move" and new_name is None:
        matches = [z for z in zones if isinstance(target, str) and target in (z["path"], z["label"])]
        if not matches and bound:
            nominated = exact_zone(target, root, protection)
            if nominated:
                matches.append(nominated)
        if len(matches) == 1:
            zone = matches[0]
            return {"mode": "move", "target": zone["path"], "targetLabel": zone["label"]}, None
        return None, "回填目标未与 zones 中唯一的路径或标签精确匹配，未采用"
    if mode == "new" and target is None:
        name = label if new_name is None else new_name
        if (not isinstance(name, str) or not name.strip() or name != name.rstrip(" .")
                or re.search(r'[\\/:*?"<>|\x00-\x1f]', name) or name.casefold() == "_organize"
                or any(z["label"].casefold() == name.casefold() for z in zones)):
            return None, "新目录名称无效或已有同名目标"
        if root is not None:
            from executor import Journal, guard
            protection = protection or Journal(root, allow_system_drive=True).protection(include_skips=True)
            try:
                proposed = guard(Path(root) / name, root, protection, descendants=True)
                if os.path.lexists(proposed):
                    return None, "已有同名目标"
            except (ValueError, OSError):
                return None, "新目录目标不可用"
        return {"mode": "new", "newName": name, "newParent": None}, None
    return None, "回答中的动作与去向不一致"


def review_id(node, group, context_id):
    """Bind an optional question to this exact user choice, never to a placement."""
    fields = [context_id, node["id"], group["id"], group["unitIds"], group["unitVersion"]]
    return _digest(fields + ([group["observationId"]] if group.get("observationId") else []))


def attach_review_questions(nodes, questions, scope=None):
    from plan_feedback import option_list

    available = {g["reviewId"]: g for n in nodes for g in n["groups"]
                 if g.get("reviewId") and (scope is None or (n["id"], g["id"]) in scope)
                 and not g.get("boundaryPending") and not g.get("conflictingAnswers")
                 and (g["suggest"].get("userDecision") or (g["suggest"].get("aiJudgement") or {}).get("deferred"))}
    for group in available.values():
        group.pop("reviewQuestion", None)
    used = set()
    for question in questions if isinstance(questions, list) else ():
        if not isinstance(question, dict):
            continue
        ids, text = question.get("reviewIds"), question.get("question")
        if (not isinstance(text, str) or not 1 <= len(text.strip()) <= 240
                or not isinstance(ids, list) or not ids
                or not all(isinstance(i, str) and i in available and i not in used for i in ids)
                or len(set(ids)) != len(ids)):
            continue
        item = dict(id=_digest(sorted(ids)), question=text.strip())
        options = option_list(question.get("options"))
        if options:
            item["options"] = options
        for ident in ids:
            available[ident]["reviewQuestion"] = item
        used.update(ids)


def apply_answers(nodes, answers_path, zones=None, *, legacy_review=False, root=None, protection=None, scope=None):
    """Match current observed questions or unique legacy names, then record judgments."""

    try:
        assert_no_links(answers_path)
        raw = Path(answers_path).read_text(encoding="utf-8-sig")
        payload = json.loads(raw)
    except SafetyError:
        raise
    except (OSError, ValueError) as exc:
        raise SafetyError(f"答案文件无法读取: {type(exc).__name__}") from exc

    items = payload.get("answers") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        raise SafetyError("答案格式错误：需要 answers 数组")
    if scope is not None:
        from plan_feedback import validate_answers
        validate_answers(nodes, items, scope)

    by_id, by_name = {}, {}
    for n in nodes:
        for g in n["groups"]:
            by_name.setdefault((n["name"], g["name"]), []).append(g)
            by_id.setdefault((n.get("id"), g.get("id")), []).append(g)

    applied = 0
    rejected = {}
    incomplete = []
    tier_rank = {"direct": 0, "verify": 1, "full": 2}

    matched = {}
    for a in items:
        if not isinstance(a, dict):
            rejected["答案项必须是对象"] = rejected.get("答案项必须是对象", 0) + 1
            continue

        bound = any(field in a for field in ANSWER_ID_FIELDS)
        fields = ANSWER_ID_FIELDS if bound else ("parent", "group")
        values = tuple(a.get(field) for field in fields)
        index = by_id if bound else by_name
        has_fields = all(isinstance(v, str) and v for v in values)
        candidates = index.get(values[:2], []) if has_fields else []
        if not has_fields:
            reason = "缺少完整的回答标识" if bound else "缺少 parent 或 group"
        elif not candidates:
            reason = "没有对应的组"
        elif len(candidates) != 1:
            reason = "有多个同名或同标识的组，请重新生成问题"
        elif bound and a["observationId"] != candidates[0].get("observationId"):
            reason = "观察依据已变化，请重新生成问题"
        else:
            reason = None
        if reason:
            rejected[reason] = rejected.get(reason, 0) + 1
            continue

        g = candidates[0]
        if g.get("suggest", {}).get("userDecision"):
            message = "此组的去向由用户决定，已保留原位"
            rejected[message] = rejected.get(message, 0) + 1
            continue
        if "unitIds" in a and a["unitIds"] != g.get("unitIds"):
            message = "单元标识与问题不一致"
            rejected[message] = rejected.get(message, 0) + 1
            continue
        matched.setdefault(id(g), (g, {}))[1][_digest(a)] = a

    for g, variants in matched.values():
        if len(variants) > 1:
            message = "同一问题收到冲突回答，请主代理裁决"
            rejected[message] = rejected.get(message, 0) + len(variants)
            g["conflictingAnswers"] = [variants[k] for k in sorted(variants)]
            g["suggest"].update(mode="keep", needsCheck=True, placementPending=True,
                                aiJudgement=None, reason=message)
            for field in ("target", "targetLabel", "newName", "newParent"):
                g["suggest"].pop(field, None)
            continue
        g.pop("conflictingAnswers", None)
        g.pop("reviewQuestion", None)
        a = next(iter(variants.values()))
        bound = "nodeId" in a
        review_only = not bound and legacy_review
        sg = g.setdefault("suggest", {})
        required_tier = verification_tier(g["name"], sg)
        cat = a.get("category") if isinstance(a.get("category"), str) else None
        label = a.get("label")
        if not isinstance(label, str) or not label:
            label = cat
        placement, problem = _answer_placement(a, zones or [], label, bound=bound, root=root, protection=protection)
        if g.get("boundaryPending"):
            problem = "第一轮边界未确认，请补查后更新单元清单"
        if placement and placement["mode"] == "move" and any(
                within(placement["target"], path) for unit in g.get("roundOne", []) for path in unit["members"]):
            problem = "目标位于来源内部"
        if placement and placement["mode"] == "new":
            required_tier = "full"
        ver = a.get("verification") if isinstance(a.get("verification"), dict) else {}
        conf = a.get("confirmation") if isinstance(a.get("confirmation"), dict) else {}

        # 原样记录 AI 交来的全部内容
        sg["aiJudgement"] = {
            "category": cat,
            "label": label,
            "target": (placement or {}).get("target"),
            "placement": placement,
            "relation": a.get("relation"),
            "planningGroup": a.get("planningGroup"),
            "unitIds": g.get("unitIds", []),
            "evidence": a.get("evidence") or [],
            "hypothesis": a.get("hypothesis") or "",
            "verification": {
                "method": ver.get("method") or "",
                "findings": ver.get("findings") or "",
                "disproved": ver.get("disproved") or [],
            },
            "confirmation": {
                "holds": conf.get("holds") if isinstance(conf.get("holds"), bool) else None,
                "confidence": conf.get("confidence") or "",
                "why": conf.get("why") or "",
                "residualRisk": conf.get("residualRisk") or "",
            },
        }
        if bound:
            sg["aiJudgement"]["observationId"] = a["observationId"]
            choice = a.get("placement", {})
            if isinstance(choice, dict) and choice.get("action", a.get("mode")) in ("uncertain", "defer"):
                sg["aiJudgement"]["deferred"] = True
            # Keep follow-ups as display data. No command, target or action is imported.
            advice = a.get("spaceAdvice")
            if (isinstance(advice, dict) and not problem and placement and placement["mode"] == "keep"
                    and advice.get("kind") in ("cache", "project", "app", "volume")
                    and isinstance(advice.get("note"), str) and 1 <= len(advice["note"].strip()) <= 240):
                sg["aiJudgement"]["spaceAdvice"] = {"kind": advice["kind"], "note": advice["note"].strip()}
            note = a.get("planNote")
            if isinstance(note, str) and 1 <= len(note.strip()) <= 240:
                sg["aiJudgement"]["planNote"] = note.strip()
            if a.get("example") is True:
                sg["aiJudgement"]["example"] = True

        # 分级：这一组需要什么强度的验证
        requested_tier = a.get("tier")
        tier = required_tier
        if isinstance(requested_tier, str) and tier_rank.get(requested_tier, -1) > tier_rank[tier]:
            tier = requested_tier
        sg["aiJudgement"]["verificationTier"] = tier
        sg["tier"] = tier

        has_confirmation = isinstance(conf.get("holds"), bool)
        has_hypothesis = isinstance(a.get("hypothesis"), str) and bool(a["hypothesis"].strip())
        has_method = isinstance(ver.get("method"), str) and bool(ver["method"].strip())
        has_findings = isinstance(ver.get("findings"), str) and bool(ver["findings"].strip())
        has_verification = has_method

        # 按级别检查完整性
        if tier == "direct":
            # 直接定：只要证据，不要求三步
            ok = bool(a.get("evidence")) or has_verification
            if not ok:
                incomplete.append((a.get("parent"), a.get("group"),
                                   True, True))
                sg["needsCheck"] = True
                sg.setdefault("evidence", []).append(
                    "标为直接定，但没有给出任何证据")
            else:
                sg["needsCheck"] = not (conf.get("holds") is True)
        elif tier == "verify":
            # 要验：至少要 method
            if not has_verification:
                incomplete.append((a.get("parent"), a.get("group"),
                                   True, False))
                sg["needsCheck"] = True
                sg.setdefault("evidence", []).append("未给出验证过程")
            else:
                sg["needsCheck"] = not (conf.get("holds") is True)
        else:  # full
            # 必须具备猜想、验证（方法与发现）和布尔确认结论。
            if not (has_hypothesis and has_method and has_findings and has_confirmation):
                incomplete.append((a.get("parent"), a.get("group"),
                                   not (has_hypothesis and has_method and has_findings), not has_confirmation))
                sg["needsCheck"] = True
                missing = []
                if not has_hypothesis:
                    missing.append("猜想")
                if not (has_method and has_findings):
                    missing.append("完整验证过程")
                if not has_confirmation:
                    missing.append("确认结论")
                sg.setdefault("evidence", []).append(
                    "必须三步但未给出" + "、".join(missing))
            else:
                sg["needsCheck"] = not (conf.get("holds") is True)

        if review_only:
            problem = "旧版回答未绑定当前观察，仅供人工复核"
        elif conf.get("confidence") == "low":
            problem = "判断置信度低，请复核"
        elif not problem and placement is None and ("unitIds" in a or sg.get("mode") != "keep"
                                                   or sg.get("trigger") in ("ambiguous", "incomplete", "uncertain")
                                                   or g.get("origin") == "uncertain"
                                                   or not (cat or label)):
            problem = "只收到类别或证据，尚未确认去向"
        if problem:
            sg["needsCheck"] = True
            sg.setdefault("evidence", []).append(problem)
        # A legacy category-only reply can settle classification without authorizing
        # a placement. Keep it out of repeated AI requests, but visible to the user.
        sg["placementPending"] = placement is None or sg["needsCheck"]
        if not sg["needsCheck"] and placement:
            for field in ("target", "targetLabel", "newName", "newParent", "unmatched", "trigger"):
                sg.pop(field, None)
            sg.update(placement)
            if placement["mode"] == "move" and not any(z["path"] == placement["target"] for z in zones or ()):
                sg.setdefault("evidence", []).append("已按完整路径核实候选目录以外的目标")
            sg["reason"] = {"keep": "复核建议保留", "move": "复核建议移动",
                            "new": "复核建议新建分类"}[placement["mode"]]

        applied += 1

    if isinstance(payload, dict) and "reviewQuestions" in payload:
        attach_review_questions(nodes, payload["reviewQuestions"], scope)
    if incomplete:
        print(f"  {len(incomplete)} 条判断的验证/确认不完整：", file=sys.stderr)
        for parent, group, no_ver, no_conf in incomplete[:10]:
            bits = []
            if no_ver:
                bits.append("无验证")
            if no_conf:
                bits.append("无确认")
            print(f"    {parent} / {group}　{'、'.join(bits)}", file=sys.stderr)

    for reason, count in rejected.items():
        print(f"  已跳过 {count} 条回答：{reason}", file=sys.stderr)
    return applied, sum(rejected.values())

def _answer_targets(answers_path, nodes):
    """Identify (nodeId, groupId) pairs explicitly targeted by an answers file."""
    try:
        assert_no_links(answers_path)
        payload = json.loads(Path(answers_path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return set()
    items = payload.get("answers") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        return set()
    by_name = {}
    for n in nodes:
        for g in n["groups"]:
            by_name.setdefault((n["name"], g["name"]), []).append((n.get("id"), g.get("id")))
    targeted = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        if any(field in item for field in ANSWER_ID_FIELDS):
            nid, gid = item.get("nodeId"), item.get("groupId")
            if isinstance(nid, str) and isinstance(gid, str):
                targeted.add((nid, gid))
        else:
            parent, group = item.get("parent"), item.get("group")
            if isinstance(parent, str) and isinstance(group, str):
                targeted.update(by_name.get((parent, group), ()))
    return targeted


def reuse_saved_decisions(nodes, ai_questions, zones, saved, root, permit, *, skip_targets=(), context=None):
    """Reuse valid, evidence-matching AI judgments from a prior snapshot; mark changed ones stale."""
    if not isinstance(saved, dict) or not isinstance(saved.get("nodes"), list):
        return 0, 0
    saved_by_id = {}
    for saved_node in saved["nodes"]:
        if not isinstance(saved_node, dict):
            continue
        node_id = saved_node.get("id")
        if not isinstance(node_id, str) or not node_id:
            node_path = saved_node.get("path")
            if not isinstance(node_path, str) or not node_path:
                continue
            node_id = os.path.normcase(os.path.normpath(node_path))
        if not isinstance(saved_node.get("groups"), list):
            continue
        for saved_group in saved_node["groups"]:
            if isinstance(saved_group, dict) and isinstance(saved_group.get("id"), str):
                saved_by_id[(node_id, saved_group["id"])] = saved_group

    by_group_id = {(n.get("id"), g.get("id")): g for n in nodes for g in n["groups"]}
    for pair, group in by_group_id.items():
        previous = saved_by_id.get(pair, {})
        if group.get("reviewId") and group["reviewId"] == previous.get("reviewId"):
            for field in ("reviewQuestion", "appliedFeedback"):
                if previous.get(field):
                    group[field] = previous[field]
    valid_zones = set()
    for z in zones or ():
        if isinstance(z, dict) and isinstance(z.get("path"), str):
            try:
                valid_zones.add(key(z["path"]))
            except (OSError, ValueError):
                continue

    reused = stale = 0
    for q in ai_questions:
        pair = (q.get("nodeId"), q.get("groupId"))
        if pair in skip_targets:
            continue
        g = by_group_id.get(pair)
        saved_group = saved_by_id.get(pair)
        if not g or not saved_group:
            continue
        saved_suggest = saved_group.get("suggest")
        saved_ai = saved_suggest.get("aiJudgement") if isinstance(saved_suggest, dict) else None
        if not isinstance(saved_ai, dict):
            if (saved_group.get("conflictingAnswers") and
                    saved_group.get("observationId") == g.get("observationId")):
                g["conflictingAnswers"] = saved_group["conflictingAnswers"]
                q["status"] = "conflict"
            continue
        if g.get("suggest", {}).get("userDecision") or saved_suggest.get("userDecision"):
            continue
        mode = saved_suggest.get("mode")
        if mode == "keep":
            mode_ok = True
        elif mode == "move":
            target = saved_suggest.get("target")
            try:
                mode_ok = isinstance(target, str) and (key(target) in valid_zones or
                    bool(exact_zone(target, root, context.protection if context else None)))
            except (OSError, ValueError):
                mode_ok = False
        elif mode == "new":
            new_name = saved_suggest.get("newName")
            new_parent = saved_suggest.get("newParent") or root
            mode_ok = (isinstance(new_name, str) and bool(new_name.strip())
                       and new_name not in (".", "..") and os.path.basename(new_name) == new_name
                       and isinstance(new_parent, str) and permit(os.path.join(new_parent, new_name)))
        else:
            mode_ok = False

        current = (
            mode_ok
            and (context is None or context.accepts(saved, saved_group, g))
            and saved_group.get("fingerprint") == g.get("fingerprint")
            and saved_group.get("observationId") == g.get("observationId")
            and saved_ai.get("observationId") == g.get("observationId")
            and observation_is_current(saved_group, root, permit)
        )
        if current:
            g["suggest"] = copy.deepcopy(saved_suggest)
            q["aiJudgement"] = copy.deepcopy(saved_ai)
            if isinstance(g["suggest"].get("tier"), str):
                q["tier"] = g["suggest"]["tier"]
            q["status"] = "needs_review" if g["suggest"].get("needsCheck") else "confirmed"
            reused += 1
        else:
            q["status"] = "stale"
            stale += 1
    return reused, stale


def evaluate_root(root, probe=None, *, allow_system_drive=False, quiet=False,
                  existing_decisions=None, reuse_existing=False, answers_path=None, replan_scope=None):
    """Build fresh, protected group decisions for both S4 and rule verification."""
    from executor import Journal, check_artifact_path, guard

    journal = Journal(root, allow_system_drive=allow_system_drive)
    root = str(journal.root)
    probe_dir = Path(probe) if probe else journal.state_dir / 'probe'
    protection = journal.protection(include_skips=True, probe=probe_dir)
    guard(root, root, protection, allow_root=True)
    if block_kind(probe_dir, protection.markers):
        raise SafetyError('阶段产物目录受保护')
    assert_no_links(probe_dir)

    decision_rules = new_decision_rules()
    _boot_rules(root, decision_rules=decision_rules, quiet=quiet)
    mapping, setup = load_policy_mapping(root)
    if mapping:
        updated = apply_policy_mapping(mapping, decision_rules=decision_rules)
        if not quiet:
            print(f"policy.json 映射已生效: {updated} 条规则, {len(mapping)} 个类别", file=sys.stderr)

    @lru_cache(maxsize=8192)
    def permitted(path):
        try:
            with read_path_check():
                guard(path, root, protection, allow_container=True)
        except (OSError, ValueError):
            return False
        return True

    @lru_cache(maxsize=8192)
    def summary_permit(path):
        try:
            with read_path_check():
                candidate = normal(path)
                if is_reparse(candidate):
                    return False
                allow_root = key(candidate) == key(root)
                guard(candidate, root, protection, allow_root=allow_root, allow_container=True)
                return (not block_kind(candidate, protection.markers)
                        and nested_policy_verdict(candidate, protection.nested_rules, allow_container=True)[0])
        except (OSError, ValueError):
            return False

    count_file = shape_file_filter(protection, permitted)
    stages = StageRecords()
    probes, units, groups = load_probes(probe_dir, permit=permitted, markers=protection.markers, stages=stages)
    index = UnitIndex(root, probes, units, groups, protection)
    confirmed_units = {ident: path for ident, path in index.sources()
                       if index.by_path[ident]["kind"] != "whole" and permitted(path)
                       and os.path.lexists(path) and not is_reparse(path)}
    nodes = build_nodes(root, probes, units, groups, protection, index=index)
    scans = DirectoryScans()
    search = dict(truncated=False, limits=[])
    zones = collect_zones(root, permit=permitted, min_files=0, count_limit=1,
                          nested_rules=protection.nested_rules, scans=scans, search=search)
    context = DecisionContext(zones, decision_rules, setup, protection)

    unmatched = []
    ai_questions = []
    name_summaries = {}

    for n in nodes:
        for g in n["groups"]:
            members = sorted(os.path.join(n["path"], member) for member in group_paths(g))
            confirmed_members = []
            seen_confirmed = set()
            for member in members:
                try:
                    resolved = confirmed_units.get(key(member))
                except (OSError, ValueError):
                    resolved = None
                if resolved:
                    resolved_key = key(resolved)
                    if resolved_key not in seen_confirmed:
                        seen_confirmed.add(resolved_key)
                        confirmed_members.append(resolved)

            suggestion, shape, group_path, candidates = recommend(
                n, g, zones, decision_rules, permitted, scans=scans, count_file=count_file)
            g["shape"] = shape
            g["suggest"] = suggestion
            suggestion["tier"] = verification_tier(g["name"], suggestion, shape)
            suggestion["aiJudgement"] = None

            trigger = needs_ai(suggestion, shape)
            if trigger == "no_rule_match" and shape and shape["kind"] not in ("empty", "mixed", "unknown"):
                unmatched.append((g["name"], shape["kind"]))
            if suggestion.get("userDecision"):
                g["reviewId"] = review_id(n, g, context.full)
                g["contextId"], _ = context.group_scope(g)
                continue
            trigger = trigger or "placement"
            suggestion["placementPending"] = True

            observed_members = []
            for path in islice(members, AI_SAMPLE_LIMIT):
                if permitted(path):
                    evidence = observe_path(path, root)
                    if evidence:
                        observed_members.append(evidence)
            named_path = os.path.join(n["path"], g["name"])
            sample_dir = group_path
            if not sample_dir and not observed_members and permitted(named_path) and os.path.isdir(named_path):
                sample_dir = named_path

            group_summary = None
            scope_key = None
            summary_witnesses = []
            summary_candidates = []
            if confirmed_members:
                candidate_summary = name_summary.summarize_sources(
                    confirmed_members, permit=summary_permit, candidates=summary_candidates, scans=scans)
                if candidate_summary.get("directories"):
                    group_summary = candidate_summary
                    summarized_paths = [row["path"] for row in group_summary["directories"]]
                    scope_digest = hashlib.sha256(
                        json.dumps([n["id"], g["id"], summarized_paths], ensure_ascii=False).encode("utf-8")
                    ).hexdigest()[:16]
                    scope_key = f"s2:{scope_digest}"
                    name_summaries[scope_key] = {
                        "scope": scope_key,
                        "sourceCount": len(confirmed_members),
                        "summary": group_summary,
                    }
                    for dir_path in summarized_paths:
                        if permitted(dir_path):
                            dir_evidence = observe_path(dir_path, root)
                            if dir_evidence:
                                summary_witnesses.append(dir_evidence)

            if group_summary is not None:
                samples = observe_sample_files(
                    None, root, permit=permitted,
                    candidates=summary_candidates,
                )
            else:
                samples = observe_sample_files(
                    sample_dir, root, permit=permitted,
                    candidates=candidates if group_path else None, scans=scans,
                )
            files = samples + [item for item in observed_members if stat.S_ISREG(item[1])]
            samples = list(dict.fromkeys(files))[:AI_SAMPLE_LIMIT]
            q = build_ai_question(g["name"], n["name"], n["path"], suggestion, shape,
                                  [os.path.basename(item[0]) for item in samples], trigger=trigger)
            q["trigger"] = trigger
            q["origin"] = g["origin"]
            q["unitIds"] = g["unitIds"]
            q["roundOne"] = g["roundOne"]
            q["boundaryPending"] = g.get("boundaryPending", False)
            q["groupReason"] = g["why"]
            q["relation"] = g["relation"]
            q["candidateLabels"] = suggestion.get("candidates", [])
            q["candidateCount"] = suggestion.get("candidateCount", 0)
            q["matchedKeys"] = suggestion.get("matchedKeys", [])
            q["preferences"] = {k: setup[k] for k in ("goal", "video_split", "tool_vs_product",
                                                       "game_split", "depth_preference") if k in setup}
            q["nodeId"] = n.get("id")
            q["groupId"] = g.get("id")
            q["status"] = "pending"
            q["triggerText"] = AI_TRIGGERS.get(trigger, "全局去向判断")
            if scope_key is not None:
                q["sampleScope"] = scope_key
            sample_folder = observe_path(sample_dir, root) if sample_dir else None
            witnesses = list(dict.fromkeys(
                observed_members + summary_witnesses + samples
                + ([sample_folder] if sample_folder else [])
            ))
            witnesses = [
                item for item in witnesses
                if Path(item[0]).parts and ".." not in Path(item[0]).parts
            ]
            g["contextId"], _ = context.group_scope(g)
            evidence = [g["contextId"], q, suggestion.get("target"), suggestion.get("newParent"), g["relation"],
                        g["why"], witnesses]
            if group_summary is not None:
                evidence.append(group_summary)
            observation_id = hashlib.sha256(json.dumps(evidence, sort_keys=True).encode("utf-8")).hexdigest()
            q["observationId"] = g["observationId"] = observation_id
            q["reviewId"] = g["reviewId"] = review_id(n, g, context.full)
            g["observationWitnesses"] = witnesses
            ai_questions.append(q)

    if reuse_existing or existing_decisions is not None:
        snapshot_path = Path(existing_decisions) if existing_decisions else journal.state_dir / 'decisions.json'
        if os.path.lexists(snapshot_path):
            checked_snapshot = check_artifact_path(snapshot_path)
            if checked_snapshot.is_file():
                try:
                    saved = json.loads(checked_snapshot.read_text(encoding='utf-8-sig'))
                except (OSError, ValueError):
                    saved = None
                if (isinstance(saved, dict) and isinstance(saved.get('root'), str)
                        and key(saved['root']) == key(root)):
                    skip_targets = replan_scope if replan_scope is not None else (
                        _answer_targets(answers_path, nodes) if answers_path else set())
                    reuse_saved_decisions(
                        nodes, ai_questions, zones, saved, root, permitted,
                        skip_targets=skip_targets, context=context,
                    )

    # ── 第二遍：从未匹配上的组里发现新类别候选 ──
    proposals = propose_new_categories(unmatched)
    if proposals and not quiet:
        print("\n发现的候选类别（≥2 组共享同一词根）:", file=sys.stderr)
        for stem, info in sorted(proposals.items(),
                                 key=lambda x: -x[1]["count"]):
            kinds = "/".join(sorted(info["kinds"])) or "?"
            print(f"  {stem:16} {info['count']} 组  形态={kinds}",
                  file=sys.stderr)
            print(f"      {'、'.join(info['members'][:3])}",
                  file=sys.stderr)

    # 把候选类别写进输出，供人确认后加入规则包
    proposal_out = {
        stem: {"count": info["count"],
               "kinds": sorted(info["kinds"]),
               "members": info["members"][:10]}
        for stem, info in proposals.items()
    }

    summary, new_dirs = summarize_decisions(nodes)
    return {
        "root": root,
        "contextId": context.full,
        "policyId": context.policy,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "nodes": nodes,
        "zones": zones,
        "summary": summary,
        "newDirs": new_dirs,
        "proposedCategories": proposal_out,
        "aiQuestions": ai_questions,
        "nameSummary": name_summaries,
        "zoneSearch": search,
        "units": {item["unitId"]: item for n in nodes for g in n["groups"] for item in g["roundOne"]},
        "preferences": {"setup": {k: setup[k] for k in ("goal", "video_split", "tool_vs_product",
                         "game_split", "depth_preference", "adult_separation", "instructions") if k in setup},
                        "mapping": mapping},
        "conflicts": [{"nodeId": k, "reason": "同一节点存在重复阶段产物"} for k in sorted(stages.conflicts)]
                     + [{"nodeId": k, "reason": why} for k in sorted(index.errors) for why in index.errors[k]]
                     + [{"nodeId": n["id"], "groupId": g["id"], "answers": g["conflictingAnswers"]}
                        for n in nodes for g in n["groups"] if g.get("conflictingAnswers")],
    }


def summarize_decisions(nodes):
    summary = dict.fromkeys(("total", "keep", "move", "new", "needCheck"), 0)
    new_dirs = {}
    for node in nodes:
        for group in node["groups"]:
            suggestion = group["suggest"]
            mode = suggestion["mode"]
            summary["total"] += 1
            summary[mode] += 1
            if (suggestion.get("needsCheck") or suggestion.get("placementPending")
                    or (group.get("observationId") and not suggestion.get("aiJudgement"))):
                summary["needCheck"] += 1
            if mode == "new" and suggestion.get("newName"):
                name = suggestion["newName"]
                entry = new_dirs.setdefault(name, {"name": name, "parent": suggestion.get("newParent"), "count": 0})
                entry["count"] += 1
    return summary, sorted(new_dirs.values(), key=lambda item: -item["count"])


def _saved_placement(group):
    suggestion = group.get('suggest')
    if not isinstance(suggestion, dict):
        return {'status': 'pending'}
    status = placement_status(group, group, current=True, user_choice=suggestion.get('userDecision'))
    result = {'status': status}
    if status == 'verified':
        result['target'] = {'keep': '@keep', 'new': suggestion.get('newName'),
                            'move': suggestion.get('target')}.get(suggestion['mode'])
    return result


def compare_plans(previous, data):
    """Keep one display-only delta. Never feed old choices into review or execution."""
    def entries(nodes):
        for node in nodes:
            if not isinstance(node, dict) or not isinstance(node.get('groups'), list):
                continue
            for group in node['groups']:
                ids = group.get('unitIds') if isinstance(group, dict) else None
                if isinstance(ids, list) and ids and all(isinstance(i, str) for i in ids):
                    yield tuple(sorted(ids)), group

    prior = dict(entries(previous['nodes']))
    for ident, group in entries(data['nodes']):
        old = prior.pop(ident, None)
        before = _saved_placement(old) if old else {'status': 'absent'}
        if before != _saved_placement(group):
            group['previousPlacement'] = before
    data['comparison'] = {'generated': previous['generated'], 'removed': len(prior)}


def main():
    from executor import write_artifact
    from safety import organize_dir

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', required=True)
    ap.add_argument('--probe')
    ap.add_argument('--out')
    ap.add_argument('--round-two', action='store_true', help='导出完整单元、候选与全局去向任务')
    ap.add_argument('--feedback', nargs='?', const='list', metavar='ID|FILE')
    ap.add_argument('--fresh', action='store_true', help='重新判断，不复用上次去向')
    ap.add_argument('--need-ai', action='store_true',
                    help='只输出需要 AI 判断的，附完整事实')
    ap.add_argument('--answers', help='AI 判断结果 JSON，回填到建议里')
    ap.add_argument('--allow-system-drive', action='store_true')
    args = ap.parse_args()
    scope = None
    try:
        if args.feedback:
            import plan_feedback
            from executor import Journal
            from ui import board_for_root
            if args.fresh or args.need_ai:
                ap.error('--feedback 使用当前方案，不能搭配 --fresh 或 --need-ai')
            if args.feedback == 'list' and (args.out or args.round_two or args.answers):
                ap.error('请指定 --feedback ID 或文件后再导出任务或回填回答')
            if args.answers and (args.out or args.round_two):
                ap.error('局部回填 --answers 不能搭配 --out 或 --round-two')
            journal = Journal(args.root, allow_system_drive=args.allow_system_drive)
            board = board_for_root(journal, probe=args.probe, sizes=False)
            if args.feedback == 'list':
                print(json.dumps(plan_feedback.inbox(journal, board), ensure_ascii=False, indent=2))
                return 0
            request, scope = plan_feedback.load_scope(journal, board, args.feedback)
            args.round_two = not args.answers
        data = evaluate_root(
            args.root, args.probe,
            allow_system_drive=args.allow_system_drive,
            existing_decisions=None if args.fresh or args.round_two else args.out,
            reuse_existing=not args.fresh,
            answers_path=args.answers,
            replan_scope=scope if args.answers else None,
        )
    except (OSError, ValueError) as exc:
        ap.error(f"无法安全读取整理范围: {exc}")
    nodes = data["nodes"]
    if scope is not None:
        current_pairs = {(n['id'], g['id']) for n in nodes for g in n['groups']}
        if any(n != 'node-decisions' and (n, g) not in current_pairs for n, g in scope):
            ap.error('反馈中的分组已发生变化，请重新核对')
        if args.answers and not scope.intersection(current_pairs):
            ap.error('该反馈涉及节点级决定，请更新对应调查记录并重新核对')
    missed = 0

    # --answers：回填 AI 判断
    if args.answers:
        try:
            from executor import Journal
            protection = Journal(data["root"], allow_system_drive=True).protection(include_skips=True, probe=args.probe)
            applied, missed = apply_answers(nodes, args.answers, zones=data["zones"], legacy_review=True,
                                            root=data["root"], protection=protection, scope=scope)
            if scope is not None:
                if missed:
                    ap.error('局部回答未全部通过校验，未更新方案')
                for node in nodes:
                    for group in node["groups"]:
                        if (node["id"], group["id"]) in scope:
                            group["appliedFeedback"] = request["id"]
                data["conflicts"] = [c for c in data["conflicts"]
                                     if (c.get("nodeId"), c.get("groupId")) not in scope]
        except SafetyError as exc:
            ap.error(str(exc))
        by_group_id = {(n["id"], g["id"]): g["suggest"] for n in nodes for g in n["groups"]}
        for n in nodes:
            for g in n["groups"]:
                if g.get("conflictingAnswers"):
                    conflict = dict(nodeId=n["id"], groupId=g["id"], answers=g["conflictingAnswers"])
                    if conflict not in data["conflicts"]:
                        data["conflicts"].append(conflict)
        for q in data["aiQuestions"]:
            suggestion = by_group_id[(q["nodeId"], q["groupId"])]
            if suggestion.get("aiJudgement"):
                q["aiJudgement"] = suggestion["aiJudgement"]
                q["tier"] = suggestion["tier"]
                q["status"] = "needs_review" if suggestion["needsCheck"] else "confirmed"
        data["summary"], data["newDirs"] = summarize_decisions(nodes)
        print(f"回填 {applied} 组判断", file=sys.stderr)

    if args.round_two:
        if args.need_ai or args.answers:
            ap.error("--round-two 仅导出全集，请单独使用")
        packet = {k: data[k] for k in ("root", "units", "zones", "zoneSearch", "preferences", "conflicts")}
        from executor import Journal
        import plan_preferences
        try:
            notes = plan_preferences.load(Journal(data["root"], allow_system_drive=args.allow_system_drive))["notes"]
        except (OSError, ValueError) as exc:
            ap.error(str(exc))
        if notes:
            packet["preferences"]["rootNotes"] = notes
        packet["questions"] = [{k: v for k, v in q.items() if k not in ("requiredOutput", "roundOne", "preferences", "sampleScope")}
                               for q in data["aiQuestions"]]
        for q in packet["questions"]:
            if q["status"] == "confirmed" and not q["aiJudgement"].get("placement"):
                q["status"] = "needs_review"
        packet["userDecisions"] = [dict(nodeId=n["id"], groupId=g["id"], unitIds=g["unitIds"], reviewId=g["reviewId"],
                                        reason=g["suggest"]["reason"])
                                   for n in nodes for g in n["groups"] if g["suggest"].get("userDecision")]
        if scope is not None:
            plan_feedback.narrow(packet, request, scope)
        payload = json.dumps(packet, ensure_ascii=False, indent=2)
        if args.out:
            def owns_packet(path):
                try:
                    old = json.loads(path.read_bytes().decode("utf-8"))
                except (ValueError, RecursionError):
                    return False
                return (isinstance(old, dict) and old.get("root") == packet["root"]
                        and old.keys() == packet.keys() and isinstance(old.get("questions"), list)
                        and old.get("feedback") == packet.get("feedback"))
            try:
                write_artifact(args.out, payload.encode("utf-8"), owns_existing=owns_packet)
            except (OSError, ValueError) as exc:
                ap.error(str(exc))
            print(f"已导出第二轮任务: {args.out}", file=sys.stderr)
        else:
            print(payload)
        return int(bool(packet["conflicts"]))

    # --need-ai：旧版疑难项筛选
    if args.need_ai:
        pending_questions = [q for q in data["aiQuestions"] if q.get("status") != "confirmed" and q["trigger"] != "placement"]
        all_summaries = data.get("nameSummary") or {}
        pending_summaries = {
            q["sampleScope"]: all_summaries[q["sampleScope"]]
            for q in pending_questions
            if isinstance(q.get("sampleScope"), str) and q["sampleScope"] in all_summaries
        }
        print(json.dumps({"questions": pending_questions, "nameSummary": pending_summaries},
                         ensure_ascii=False, indent=2))
        return 1 if pending_questions or missed else 0

    out = Path(args.out) if args.out else organize_dir(data["root"]) / 'decisions.json'

    def prepare_comparison(path):
        raw = path.read_bytes()
        try:
            saved = json.loads(raw.decode('utf-8-sig'))
        except ValueError:
            return None
        revision = hashlib.sha256(raw).digest()
        del raw
        if (isinstance(saved, dict) and saved.get('root') == data['root']
                and isinstance(saved.get('generated'), str) and isinstance(saved.get('nodes'), list)
                and isinstance(saved.get('zones'), list) and isinstance(saved.get('summary'), dict)
                and isinstance(saved.get('aiQuestions'), list)):
            if saved.get('contextId'):
                compare_plans(saved, data)
            return revision

    try:
        from executor import check_artifact_path
        previous = prepare_comparison(check_artifact_path(out)) if os.path.lexists(out) else None
        write_artifact(out, json.dumps(data, ensure_ascii=False, indent=2).encode('utf-8'),
                       owns_existing=lambda path: previous is not None and previous == hashlib.sha256(path.read_bytes()).digest())
    except (OSError, ValueError) as exc:
        ap.error(str(exc))

    print(f'已生成: {out}')
    summary = data["summary"]
    print(f'  {len(nodes)} 节点 / {summary["total"]} 组')
    print(f'  保持原位 {summary["keep"]} · 移到已有区 {summary["move"]} · 建议新建 {summary["new"]}')
    print(f'  需确认 {summary["needCheck"]} 组')
    if data["newDirs"]:
        print('  建议新建的目录:')
        for d in data["newDirs"]:
            parent = d["parent"] or "根目录"
            print(f'    {parent} / {d["name"]}　({d["count"]} 组)')
    return int(bool(missed or data["conflicts"]))


if __name__ == '__main__':
    sys.exit(main())
