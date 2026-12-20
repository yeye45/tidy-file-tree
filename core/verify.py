#!/usr/bin/env python3
"""
verify.py —— 用已知答案的样本验证判据

单元测试验的是"函数对不对"，这里验的是"判断准不准"。
两者不同：函数可以全对，但组合起来的判断仍可能错。

三类验证：
  ① 判据回归      给样本 + 期望结论，跑一遍看命中率
  ② 真实盘回归    记录人工确认过的判断，防止后续改动打破
  ③ 规则覆盖      规则包的类别能覆盖多少真实内容

用法：
    python core/verify.py run cases/               跑全部用例
    python core/verify.py run cases/ --verbose     显示每个用例结果
    python core/verify.py record <root> <out.json> 从当前判断生成用例
    python core/verify.py coverage <root>          规则覆盖统计
    python core/verify.py sample SNAPSHOT [--count 100] [--seed 0] [--out FILE]
    python core/verify.py score SNAPSHOT SAMPLE
"""
import argparse
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

HERE = Path(__file__).resolve().parent


def load_cases(path):
    """加载用例。支持单文件或目录。"""
    p = Path(path)
    cases = []
    if p.is_file():
        files = [p]
    elif p.is_dir():
        files = sorted(p.glob("*.json"))
    else:
        raise FileNotFoundError(f"用例路径不存在: {path}")

    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            print(f"跳过 {f.name}: {exc}", file=sys.stderr)
            continue
        items = data.get("cases") if isinstance(data, dict) else data
        if not isinstance(items, list):
            continue
        for c in items:
            if isinstance(c, dict):
                c["_source"] = f.name
                if isinstance(data, dict):
                    c["_verifyContext"] = {
                        key: data[key] for key in ("policyMapping", "rulePack")
                        if isinstance(data.get(key), dict)
                    }
                if isinstance(data, dict) and isinstance(data.get("zones"), list):
                    c.setdefault("zones", data["zones"])
                cases.append(c)
    return cases


def _zones_from_rules(decisions_mod):
    """从当前 CROSS_RULES 的 to 列表造候选区。

    验证 suggest 时如果没给 zones，规则匹配上了也没地方可去，
    结果永远是 keep——那样测不出任何东西。
    """
    zones = []
    seen = set()
    for rule in getattr(decisions_mod, "CROSS_RULES", []):
        for name in rule.get("to") or []:
            if name and name not in seen:
                seen.add(name)
                zones.append({
                    "path": f"/virtual/{name}",
                    "label": name,
                    "depth": 1,
                    "files": 10,
                })
    return zones


def run_case(case, decisions_mod, rule_state=None):
    """跑一个用例，返回 (通过, 说明)。"""
    kind = case.get("kind", "suggest")

    if kind == "shape":
        # 验内容形态检测
        path = case.get("path")
        expect = case.get("expect")
        if not path or not os.path.isdir(path):
            return None, "路径不存在，跳过"
        shape = decisions_mod.content_shape(path)
        if not shape:
            return False, "无法采样"
        actual = shape.get("kind")
        return (actual == expect,
                f"期望 {expect} / 实际 {actual}"
                f"（主类型 {shape.get('dominant')} "
                f"{shape.get('ratio', 0):.0%}）")

    if kind == "stem":
        # input 优先；没有就用 name（用例名本身就是输入的情况）
        src = case.get("input") or case.get("name") or ""
        actual = decisions_mod.name_stem(src)
        expect = case.get("expect", "")
        return (actual == expect,
                f"{src!r} → 期望 {expect!r} / 实际 {actual!r}")

    if kind == "decision":
        # Curated semantic ground truth. Mechanical fields (e.g. extensions,
        # installer layout) are recorded as evidence; destination may require
        # human interpretation and is never inferred from a keyword here.
        required = ("stage", "caseType", "evidence", "expectedCategory")
        missing = [key for key in required if not case.get(key)]
        if missing:
            return False, "缺少基准字段: " + ", ".join(missing)
        if case.get("caseType") not in ("mechanical", "semantic"):
            return False, "caseType 必须为 mechanical 或 semantic"
        if case.get("stage") not in ("S1", "S2", "S3"):
            return False, "stage 必须为 S1/S2/S3"
        return True, (f"{case['stage']} {case['caseType']} 基准记录完整；"
                      f"期望类别 {case['expectedCategory']}（需据列出的证据判断）")

    if kind == "suggest":
        # 验建议
        shape = case.get("shape")
        path = case.get("path")

        zones = case.get("zones")
        if zones is None:
            # 没给 zones 时，从规则包的 categories.suggest 造一份
            # 否则什么都匹配不上，全返回 keep，测了等于没测
            zones = _zones_from_rules(rule_state or decisions_mod)

        sug = decisions_mod.suggest_group(
            case.get("group", ""), case.get("parent", ""),
            zones, node_path=case.get("nodePath"),
            group_path=path if (path and os.path.isdir(path)) else None, shape=shape,
            decision_rules=rule_state or decisions_mod,
            keep_together=case.get("keep_together") is True,
            member_paths=case.get("modelMembers") or ())

        expect_mode = case.get("expectMode")
        expect_check = case.get("expectNeedsCheck")
        ok = True
        parts = []
        if expect_mode:
            hit = sug["mode"] == expect_mode
            ok = ok and hit
            parts.append(f"mode 期望 {expect_mode} / 实际 {sug['mode']}")
        if expect_check is not None:
            hit = bool(sug.get("needsCheck")) == bool(expect_check)
            ok = ok and hit
            parts.append(f"needsCheck 期望 {expect_check} / "
                         f"实际 {sug.get('needsCheck')}")
        for field, expected in (("target", "expectTarget"), ("category", "expectCategory")):
            if expected in case:
                actual = sug.get(field)
                ok = ok and actual == case[expected]
                parts.append(f"{field} 期望 {case[expected]} / 实际 {actual}")
        if not parts:
            return False, "suggest 用例缺少预期结果"
        return ok, "；".join(parts)

    return None, f"未知用例类型: {kind}"


def cmd_run(args):
    import decisions as dec_mod
    import rules

    cases = load_cases(args.path)
    if not cases:
        print("没有用例")
        return 1

    try:
        base_pack = rules.load()
    except Exception:
        base_pack = {"_missing": True}

    passed = failed = skipped = manual_review = 0
    failures = []
    rule_states = {}

    for c in cases:
        try:
            source = c["_source"]
            state = rule_states.get(source)
            if state is None:
                context = c.get("_verifyContext") or {}
                root_pack = context.get("rulePack")
                if isinstance(root_pack, dict):
                    state = dec_mod.new_decision_rules()
                    pack = root_pack
                else:
                    state = SimpleNamespace(
                        CROSS_RULES=[dict(rule) for rule in dec_mod.CROSS_RULES],
                        CATEGORY_NODE_NAMES=set(dec_mod.CATEGORY_NODE_NAMES),
                        NEW_CATEGORIES=dec_mod.NEW_CATEGORIES,
                    )
                    pack = base_pack
                if not pack.get("_missing"):
                    rules.apply_to(pack, decisions_mod=state)
                mapping = context.get("policyMapping")
                if isinstance(mapping, dict):
                    dec_mod.apply_policy_mapping(mapping, decision_rules=state)
                rule_states[source] = state
            ok, msg = run_case(c, dec_mod, state)
        except Exception as exc:
            ok, msg = False, f"异常 {type(exc).__name__}: {exc}"

        name = c.get("name") or c.get("group") or c.get("path") or "?"
        src = c.get("_source", "")

        if ok is None:
            skipped += 1
            if args.verbose:
                print(f"  跳过  {name:36} {msg}")
        elif ok and c.get("kind", "suggest") == "decision":
            manual_review += 1
            if args.verbose:
                print(f"  审阅  {name:36} {msg}")
        elif ok:
            passed += 1
            if args.verbose:
                print(f"  ✓     {name:36} {msg}")
        else:
            failed += 1
            failures.append((name, src, msg))
            print(f"  ✗     {name:36} {msg}")

    total = passed + failed
    print()
    print(f"通过 {passed} / {total}"
          + (f" · 跳过 {skipped}" if skipped else "")
          + (f" · 待人工判断 {manual_review}" if manual_review else ""))
    if failures:
        print()
        print("失败明细:")
        for name, src, msg in failures:
            print(f"  [{src}] {name}")
            print(f"      {msg}")
    return 0 if not failed else 1


def cmd_record(args):
    """从当前判断生成用例——人工确认后作为回归基准。"""
    from decisions import MODEL_EXTENSIONS, evaluate_root, group_paths
    from executor import artifact_has_signature, write_artifact

    evaluation = evaluate_root(args.root, allow_system_drive=True, quiet=True)
    from decisions import load_policy_mapping
    policy_mapping, _ = load_policy_mapping(args.root)
    import rules
    rule_pack = rules.load_for_root(args.root)
    cases = []
    for n in evaluation["nodes"]:
        for g in n["groups"]:
            suggestion = g["suggest"]
            model = next((Path(path).name for path in group_paths(g)
                          if Path(path).suffix.casefold() in MODEL_EXTENSIONS), None)
            cases.append({
                "name": f"{n['name']} / {g['name']}",
                "kind": "suggest",
                "group": g["name"],
                "parent": n["name"],
                "nodePath": n["path"],
                "shape": g.get("shape"),
                **({"keep_together": True} if g.get("keep_together") else {}),
                **({"modelMembers": [model]} if model else {}),
                "expectMode": suggestion["mode"],
                "expectNeedsCheck": bool(suggestion.get("needsCheck")),
                **({"expectTarget": suggestion["target"]}
                   if suggestion.get("target") is not None else {}),
                **({"expectCategory": suggestion["category"]}
                   if suggestion.get("category") is not None else {}),
            })

    out = {
        "_about": "从当前判断自动生成。人工确认后作为回归基准。",
        "_root": evaluation["root"],
        "zones": evaluation["zones"],
        "policyMapping": policy_mapping,
        "rulePack": rule_pack,
        "cases": cases,
    }
    signature = json.dumps({"_about": out["_about"]}, ensure_ascii=False)[1:-1].encode('utf-8')
    write_artifact(args.out, json.dumps(out, ensure_ascii=False, indent=2).encode('utf-8'),
                   owns_existing=lambda path: artifact_has_signature(path, signature))
    print(f"已生成 {len(cases)} 个用例: {args.out}")
    print("  注意：这是当前判断的快照，不等于正确。")
    print("  要作为回归基准，得先人工核对一遍。")
    return 0


def cmd_coverage(args):
    """规则包能覆盖多少真实内容。"""
    from decisions import evaluate_root

    evaluation = evaluate_root(args.root, allow_system_drive=True, quiet=True)
    questions = {(q["nodeId"], q["groupId"]): q["trigger"] for q in evaluation["aiQuestions"]}
    stats = {"total": 0, "matched": 0, "unmatched": 0, "kept": 0, "pending": 0}
    unmatched_names = []

    for n in evaluation["nodes"]:
        for g in n["groups"]:
            stats["total"] += 1
            suggestion = g["suggest"]
            trigger = questions.get((n["id"], g["id"]))
            if trigger or suggestion.get("needsCheck"):
                stats["pending"] += 1
            if trigger == "no_rule_match" or suggestion.get("unmatched"):
                stats["unmatched"] += 1
                unmatched_names.append(g["name"])
            elif suggestion["mode"] in ("move", "new") or suggestion.get("category"):
                stats["matched"] += 1
            else:
                stats["kept"] += 1

    total = stats["total"] or 1
    print(f"规则覆盖统计  ({evaluation['root']})")
    print(f"  总组数        {stats['total']}")
    print(f"  已匹配        {stats['matched']}  "
          f"({stats['matched']/total:.0%})")
    print(f"  未匹配        {stats['unmatched']}  "
          f"({stats['unmatched']/total:.0%})")
    print(f"  原位保留      {stats['kept']}  ({stats['kept']/total:.0%})")
    print(f"  需人工/AI     {stats['pending']}  ({stats['pending']/total:.0%})")

    if unmatched_names:
        print()
        print("未匹配的组（这些是规则包该补的）:")
        for name in unmatched_names[:20]:
            print(f"  {name}")
        if len(unmatched_names) > 20:
            print(f"  …另有 {len(unmatched_names)-20} 个")

    return 0


def cmd_sample(args):
    """从 S4 快照抽取可复现的盲评样本，标准输出 JSON，可选安全写入新文件。"""
    import assessment
    from executor import write_artifact
    from safety import SafetyError

    snapshot = assessment.read_snapshot(args.snapshot)
    sample = assessment.make_sample(snapshot, count=args.count, seed=args.seed)
    payload = json.dumps(sample, ensure_ascii=False, indent=2)
    if args.out is not None:
        if not isinstance(args.out, str) or not args.out.strip():
            raise SafetyError("输出文件路径不能为空")
        write_artifact(args.out, (payload + "\n").encode("utf-8"))
    print(payload)
    return 0


def cmd_score(args):
    """对比人工标注样本与 S4 快照，标准输出 JSON 评分报告。"""
    import assessment

    snapshot = assessment.read_snapshot(args.snapshot)
    sample = assessment.read_sample(args.sample)
    report = assessment.score(snapshot, sample)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("run", help="跑用例")
    s.add_argument("path")
    s.add_argument("--verbose", action="store_true")
    s.set_defaults(func=cmd_run)

    s = sub.add_parser("record", help="从当前判断生成用例")
    s.add_argument("root")
    s.add_argument("out")
    s.set_defaults(func=cmd_record)

    s = sub.add_parser("coverage", help="规则覆盖统计")
    s.add_argument("root")
    s.set_defaults(func=cmd_coverage)

    s = sub.add_parser("sample", help="从 S4 快照抽取盲评样本")
    s.add_argument("snapshot", metavar="SNAPSHOT")
    s.add_argument("--count", type=int, default=100)
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--out", metavar="FILE")
    s.set_defaults(func=cmd_sample)

    s = sub.add_parser("score", help="按标注样本给 S4 快照打分")
    s.add_argument("snapshot", metavar="SNAPSHOT")
    s.add_argument("sample", metavar="SAMPLE")
    s.set_defaults(func=cmd_score)

    args = p.parse_args(argv)
    sys.path.insert(0, str(HERE))
    try:
        return args.func(args)
    except (OSError, ValueError) as exc:
        detail = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        print(f"无法完成验证: {detail}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
