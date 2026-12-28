#!/usr/bin/env python3
"""
TidyFileTree — 根据目录结构整理文件

统一入口。子命令对应六个阶段：

    tidy-file-tree scan     <root>            观察一个目录的信号（S1/S2 的原料）
    tidy-file-tree coverage <root>            覆盖检查：有没有节点被跳过（S6）
    tidy-file-tree plan     <root>            从探针结果生成待批清单（S4）
    tidy-file-tree apply    <root> [--actions] 执行
    tidy-file-tree undo     <root>            逆序撤销
    tidy-file-tree recover  <root>            中断恢复
    tidy-file-tree ui       <root>            生成决策界面
    tidy-file-tree history  <root>            查看执行历史

也可以直接用 core/ 下的模块：
    python core/signals.py <dir> --json
    python core/coverage.py <root>
    python core/ui.py --root <root>

设计边界：不删除、不猜、一切经 journal 可回滚。
"""
import argparse
import importlib.util
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORE = HERE / "core"

# core/ 下的模块互相用扁平导入（import decisions / from safety import ...），
# 所以 core/ 必须在 sys.path 上。
# 源码目录下能跑是因为当前工作目录恰好包含它——那是隐式依赖，
# wheel 安装到别处就断了。显式加进来。
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))
# rules/default.json 按 HERE/"rules" 查找，安装后仍然是同目录，不用改。
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def _load(name, files):
    """按文件名加载 core 下的模块。

    不要求 core/ 是包——用 spec_from_file_location 直接加载。
    """
    path = CORE / files
    if not path.is_file():
        sys.exit(f"缺少 {files}（在 {CORE} 下找不到）")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def cmd_scan(args):
    from safety import SafetyError
    if os.name == 'nt' and any('"' in path for path in args.paths):
        raise SafetyError('扫描路径中出现了引号。PowerShell 中请将盘根写为 C:/，其他路径去掉末尾反斜杠。')
    if args.tree:
        if args.json or len(args.paths) > 1:
            raise SafetyError('--tree 每次只查看一个目录，不能与 --json 同用')
        scanner = _load('scan_tree', 'scan_tree.py')
        return scanner.main(args.paths[0] if args.paths else os.getcwd(), args.depth,
                            args.lang, open_browser=not args.no_open, by_size=args.size)
    sig = _load("signals", "signals.py")
    targets = args.paths or [os.getcwd()]
    results = [sig.analyze(p, totals=args.size) for p in targets]
    if args.json:
        import json
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        for r in results:
            print(sig.fmt(r))
    return int(any(not r.get("complete", True) for r in results))


def cmd_coverage(args):
    cov = _load("coverage", "coverage.py")
    argv = [args.root]
    if args.probe:
        argv.extend(['--probe', args.probe])
    if args.json:
        argv.append('--json')
    return cov.main(argv)


def cmd_plan(args):
    ex = _load("executor", "executor.py")
    argv = ["plan", "--root", args.root]
    if args.probe:
        argv += ["--probe", args.probe]
    if args.policy:
        argv += ["--policy", args.policy]
    if args.out:
        argv += ["--out", args.out]
    if args.dry_run:
        argv.append("--dry-run")
    if args.allow_system_drive:
        argv.append("--allow-system-drive")
    return ex.main(argv)


def cmd_apply(args):
    ex = _load("executor", "executor.py")
    argv = ["apply", "--root", args.root]
    if args.actions:
        argv += ["--actions", args.actions]
    elif args.plan:
        argv += ["--plan", args.plan]
    elif args.rename:
        argv += ["--rename"] + list(args.rename)
    else:
        sys.exit("apply 需要 --actions、--plan 或 --rename 之一")
    if args.reason != "-":
        argv += ["--reason", args.reason]
    if args.dry_run:
        argv.append("--dry-run")
    if args.receipt:
        argv += ["--receipt", args.receipt]
    if args.preview_html:
        argv += ["--preview-html", args.preview_html, "--lang", args.lang]
    if args.json:
        argv.append("--json")
    argv += ["--batch-size", str(args.batch_size)]
    if args.allow_cross_drive:
        argv.append("--allow-cross-drive")
    if args.allow_system_drive:
        argv.append("--allow-system-drive")
    for destination_root in args.destination_root:
        argv += ["--destination-root", destination_root]
    return ex.main(argv)


def cmd_undo(args):
    ex = _load("executor", "executor.py")
    argv = ["undo", "--journal", args.journal]
    if args.run_id:
        argv += ["--run-id", args.run_id]
    elif args.last:
        argv.append("--last")
    elif args.seq is not None:
        argv += ["--seq", str(args.seq)]
    elif getattr(args, "exact_seq", None) is not None:
        argv += ["--exact-seq", str(args.exact_seq)]
    elif args.list:
        argv.append("--list")
    else:
        sys.exit("undo 需要 --run-id、--last、--seq、--exact-seq 或 --list 之一")
    if args.dry_run:
        argv.append("--dry-run")
    if args.allow_system_drive:
        argv.append("--allow-system-drive")
    return ex.main(argv)


def cmd_recover(args):
    ex = _load("executor", "executor.py")
    argv = ["recover", "--root", args.root]
    if args.allow_system_drive:
        argv.append("--allow-system-drive")
    return ex.main(argv)


def cmd_history(args):
    history = _load("history", "history.py")
    return history.main(args)


def cmd_progress(args):
    prog = _load("progress", "progress.py")
    return prog.main(
        args.root,
        lang=args.lang,
        probe=args.probe,
        out=args.out,
        open_browser=not args.no_open,
        interval=args.interval,
    )


def cmd_markers(args):
    ex = _load("executor", "executor.py")
    argv = ["markers", "--root", args.root, "--action", args.action, "--by", args.by, "--note", args.note]
    if args.path:
        argv += ["--path", args.path]
    if args.kind:
        argv += ["--kind", args.kind]
    if args.allow_system_drive:
        argv.append("--allow-system-drive")
    return ex.main(argv)


def cmd_ui(args):
    ui = _load("ui", "ui.py")
    argv = ["--root", args.root, "--lang", args.lang]
    if args.size:
        argv.append("--size")
    if args.probe:
        argv += ["--probe", args.probe]
    if args.decisions:
        argv += ["--decisions", args.decisions]
    if args.out:
        argv += ["--out", args.out]
    if args.open and not args.no_open:
        argv.append("--open")
    if args.no_open:
        argv.append("--no-open")
    if args.allow_system_drive:
        argv.append("--allow-system-drive")
    old = sys.argv
    sys.argv = ["ui"] + argv
    try:
        return ui.main()
    finally:
        sys.argv = old


def cmd_decisions(args):
    dec = _load("decisions", "decisions.py")
    argv = ["--root", args.root]
    if args.round_two:
        argv.append("--round-two")
    if args.feedback:
        argv += ["--feedback", args.feedback]
    if args.fresh:
        argv.append("--fresh")
    if args.need_ai:
        argv.append("--need-ai")
    if args.answers:
        argv += ["--answers", args.answers]
    if args.out:
        argv += ["--out", args.out]
    if args.probe:
        argv += ["--probe", args.probe]
    if args.allow_system_drive:
        argv.append("--allow-system-drive")
    old = sys.argv
    sys.argv = ["decisions"] + argv
    try:
        return dec.main()
    finally:
        sys.argv = old


def cmd_verify(args):
    ver = _load("verify", "verify.py")
    if args.action == "run":
        argv = ["run", args.path or "cases/"]
        if args.verbose:
            argv.append("--verbose")
    elif args.action == "record":
        if not args.root or not args.out:
            sys.exit("record 需要 --root 和 --out")
        argv = ["record", args.root, args.out]
    elif args.action in ("sample", "score"):
        if not args.path:
            sys.exit("verify sample/score 需要 decisions.json")
        argv = [args.action, args.path]
        if args.action == "sample":
            argv.extend(["--count", str(args.count), "--seed", str(args.seed)])
            if args.out:
                argv.extend(["--out", args.out])
        elif args.sample_file:
            argv.append(args.sample_file)
        else:
            sys.exit("verify score 需要标注过的样本文件")
    else:  # coverage
        if not args.root:
            sys.exit("coverage 需要 --root")
        argv = ["coverage", args.root]
    old = sys.argv
    sys.argv = ["verify"] + argv
    try:
        return ver.main(argv)
    finally:
        sys.argv = old


def cmd_rules(args):
    r = _load("rules", "rules.py")
    if args.action == "show":
        argv = ["show"]
        if args.file:
            argv += ["--file", args.file]
    elif args.action == "check":
        if not args.file:
            sys.exit("check 需要 --file")
        argv = ["check", args.file]
    else:  # sync
        argv = ["sync"]
        if args.url:
            argv += ["--url", args.url]
    old = sys.argv
    sys.argv = ["rules"] + argv
    try:
        return r.main(argv)
    finally:
        sys.argv = old


def cmd_setup(args):
    su = _load("setup", "setup.py")
    argv = [args.action]
    if args.action == "apply":
        ans = getattr(args, "answers_pos", None) or getattr(args, "answers", None)
        if not ans:
            sys.exit("用法: tidy-file-tree setup apply <root> <answers.json>")
        argv += [args.root, ans]
        if getattr(args, "allow_system_drive", False):
            argv.append("--allow-system-drive")
    else:
        argv.append(args.root)
        if args.action == "ask" and getattr(args, "adult_content_found", False):
            argv.append("--adult-content-found")
    old = sys.argv
    sys.argv = ["setup"] + argv
    try:
        return su.main(argv)
    finally:
        sys.argv = old


def cmd_skill_path(args):
    """Locate the Skill in a checkout, a target install or an installed wheel."""
    from importlib.metadata import distribution, PackageNotFoundError
    candidates = [HERE, HERE / "share" / "tidy-file-tree"]
    try:
        dist = distribution("tidy-file-tree")
        candidates.extend(Path(dist.locate_file(item)).parent for item in dist.files or ()
                          if item.as_posix().endswith("share/tidy-file-tree/SKILL.md"))
    except PackageNotFoundError:
        pass
    for folder in candidates:
        if (folder / "SKILL.md").is_file() and (folder / "references" / "probe-task.md").is_file():
            print(folder.resolve())
            return 0
    sys.exit("无法定位 TidyFileTree Skill，请使用完整源码或重新安装 wheel")


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    # Choose the help language before argparse formats any help text.
    languages = ("zh-CN", "en")
    language_parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    language_parser.add_argument("--lang", default="zh-CN")
    requested, _ = language_parser.parse_known_args(argv)

    def text(zh, en):
        return en if requested.lang == "en" else zh

    language_help = text("帮助与界面语言", "Language for CLI help and the interface")
    p = argparse.ArgumentParser(
        prog="tidy-file-tree",
        description=text(__doc__, "TidyFileTree groups files by directory structure. "
                         "Review and preview a plan before moving files."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--lang", choices=languages, default="zh-CN", help=language_help)
    sub = p.add_subparsers(dest="command", required=True)

    def command(name, zh, en):
        description = text(zh, en)
        return sub.add_parser(name, help=description, description=description)

    sys_drive_help = text(
        "显式允许整理系统盘根目录（如 C:\\），状态写入用户目录而非 C:\\_organize",
        "Explicitly allow organizing the system drive root (state is stored in user app data)",
    )

    s = command("skill-path", "显示宿主可加载的 Skill 目录", "Locate the bundled Skill directory")
    s.set_defaults(func=cmd_skill_path)

    s = command("scan", "观察目录的信号（只读）", "Inspect directory structure (read-only)")
    s.add_argument("paths", nargs="*")
    s.add_argument("--json", action="store_true")
    s.add_argument("--size", action="store_true", help=text("递归统计文件大小和数量，树模式按已扫描体积排序", "Total files and bytes, or sort the tree by scanned size"))
    s.add_argument("--tree", action="store_true", help=text("在浏览器查看实时目录判断树", "Open a live directory assessment tree"))
    s.add_argument("--depth", type=int, default=3, help=text("目录树最大深度，默认 3", "Maximum tree depth; defaults to 3"))
    s.add_argument("--no-open", action="store_true", help=text("树模式只输出本地地址", "Print the local tree URL without opening a browser"))
    s.add_argument("--allow-system-drive", action="store_true", help=sys_drive_help)
    s.add_argument("--lang", choices=languages, default=argparse.SUPPRESS, help=language_help)
    s.set_defaults(func=cmd_scan)

    s = command("coverage", "覆盖检查", "Check for directories missing review records")
    s.add_argument("root")
    s.add_argument("--probe")
    s.add_argument("--json", action="store_true")
    s.add_argument("--allow-system-drive", action="store_true", help=sys_drive_help)
    s.set_defaults(func=cmd_coverage)

    s = command("plan", "生成待批清单", "Generate an action plan")
    s.add_argument("root")
    s.add_argument("--probe")
    s.add_argument("--policy", help=text("计划的审批策略，可指定额外的禁区",
                                        "Approval policy and optional additional protected paths"))
    s.add_argument("--out")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--allow-system-drive", action="store_true", help=sys_drive_help)
    s.set_defaults(func=cmd_plan)

    s = command("apply", "执行", "Preview or apply file actions")
    s.add_argument("root")
    s.add_argument("--actions")
    s.add_argument("--plan")
    s.add_argument("--rename", nargs=2)
    s.add_argument("--reason", default="-")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--receipt", help=text("预演时写入新的 JSON 清单，执行时核对同一清单",
                                         "Write a JSON receipt during preview and verify it when applying"))
    s.add_argument("--preview-html", help=text("将 --dry-run 结果保存为图形预演页面",
                                              "Save --dry-run results as an offline preview page"))
    s.add_argument("--lang", choices=languages, default=argparse.SUPPRESS, help=language_help)
    s.add_argument("--batch-size", type=int, default=50)
    s.add_argument("--json", action="store_true", help=text("输出 JSON 执行摘要", "Output a JSON execution summary"))
    s.add_argument("--allow-cross-drive", action="store_true")
    s.add_argument("--destination-root", action="append", default=[],
                   help=text("显式授权的外部目标根目录，可重复指定",
                             "Authorized external destination root; may be repeated"))
    s.add_argument("--allow-system-drive", action="store_true", help=sys_drive_help)
    s.set_defaults(func=cmd_apply)

    s = command("undo", "逆序撤销", "Undo recorded actions in reverse order")
    s.add_argument("--journal", required=True)
    selection = s.add_mutually_exclusive_group(required=True)
    selection.add_argument("--run-id")
    selection.add_argument("--last", action="store_true")
    selection.add_argument("--seq", type=int, help=text("撤销截至该序号的正向动作", "Undo original actions up through this sequence"))
    selection.add_argument("--exact-seq", type=int, help=text("只撤销指定的已完成动作", "Undo only the specified completed action"))
    selection.add_argument("--list", action="store_true")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--allow-system-drive", action="store_true", help=sys_drive_help)
    s.set_defaults(func=cmd_undo)

    s = command("recover", "中断恢复", "Recover interrupted actions")
    s.add_argument("root")
    s.add_argument("--allow-system-drive", action="store_true", help=sys_drive_help)
    s.set_defaults(func=cmd_recover)

    s = command("history", "生成只读执行历史与历史文件管理器", "Generate read-only execution history and historical file explorer")
    s.add_argument("root")
    s.add_argument("--out", help=text("输出 HTML，默认写入 _organize/history.html",
                                      "Output HTML; defaults to _organize/history.html"))
    s.add_argument("--open", action="store_true")
    s.add_argument("--serve", action="store_true",
                   help=text("启动本地实时历史文件管理器（支持一键在资源管理器定位现位置）",
                             "Start a local live historical file explorer (supports native reveal in file manager)"))
    s.add_argument("--no-open", action="store_true",
                   help=text("--serve 模式下只输出本地地址，不自动打开浏览器",
                             "With --serve, print the local URL without opening a browser"))
    s.add_argument("--lang", choices=languages, default=argparse.SUPPRESS, help=language_help)
    s.add_argument("--allow-system-drive", action="store_true", help=sys_drive_help)
    s.set_defaults(func=cmd_history)

    s = command("progress", "打开只读实时进度页（S0–S6）", "Open a live read-only progress dashboard (S0-S6)")
    s.add_argument("root")
    s.add_argument("--probe", help=text("自定义 probe 目录，默认自动读取状态目录", "Custom probe directory"))
    s.add_argument("--out", help=text("另存为离线静态进度快照 (.html)", "Save an offline static progress snapshot (.html)"))
    s.add_argument("--no-open", action="store_true", help=text("只打印本地地址，不自动打开浏览器", "Print local URL without opening browser"))
    s.add_argument("--interval", type=float, default=1.2, help=text("实时轮询间隔（秒），默认 1.2", "Live polling interval in seconds; default 1.2"))
    s.add_argument("--allow-system-drive", action="store_true", help=sys_drive_help)
    s.add_argument("--lang", choices=languages, default=argparse.SUPPRESS, help=language_help)
    s.set_defaults(func=cmd_progress)

    s = command("markers", "管理保护标记", "Manage path protection markers")
    s.add_argument("root")
    s.add_argument("--action", choices=("list", "add", "remove", "check", "pending", "secrets"), default="list")
    s.add_argument("--path")
    s.add_argument("--kind", choices=("SECRET", "FOREIGN", "WORKSPACE", "NO_TOUCH", "ASK", "NOTE"))
    s.add_argument("--by", choices=("user", "inferred"), default="inferred")
    s.add_argument("--note", default="-")
    s.add_argument("--allow-system-drive", action="store_true", help=sys_drive_help)
    s.set_defaults(func=cmd_markers)

    s = command("setup", "整理前的一次性确认", "Configure sorting preferences before organizing")
    s.add_argument("action", choices=("ask", "apply", "show"))
    s.add_argument("root")
    s.add_argument("answers_pos", nargs="?", help=text("apply 时的答案文件", "Answer file for setup apply"))
    s.add_argument("--allow-system-drive", action="store_true", help=sys_drive_help)
    s.add_argument("--adult-content-found", action="store_true",
                   help=text("仅当扫描确认成人内容后，用于 ask 的补充问题",
                             "For setup ask after a scan confirms adult content"))
    s.set_defaults(func=cmd_setup)

    s = command("decisions", "算建议 / 生成 AI 问题 / 回填答案",
                "Suggest destinations, export AI questions, and import AI answers")
    s.add_argument("root")
    s.add_argument("--probe")
    s.add_argument("--out", help=text("输出方案，搭配 --round-two 或 --feedback ID|FILE 时另存 UTF-8 任务包",
                                      "Save decisions or export a UTF-8 task packet with --round-two or --feedback ID|FILE"))
    s.add_argument("--round-two", action="store_true", help=text("导出全局去向任务", "Export all placement tasks"))
    s.add_argument("--feedback", nargs="?", const="list", metavar="ID|FILE",
                   help=text("列出本地反馈，或按指定反馈局部规划", "List feedback or replan an ID or file"))
    s.add_argument("--fresh", action="store_true", help=text("不复用已存去向", "Ignore previous placements"))
    s.add_argument("--need-ai", action="store_true",
                   help=text("只输出需要 AI 判断的问题清单", "Output only questions that need AI review"))
    s.add_argument("--answers", help=text("AI 判断结果 JSON，回填", "Import AI answers from JSON"))
    s.add_argument("--allow-system-drive", action="store_true", help=sys_drive_help)
    s.set_defaults(func=cmd_decisions)

    s = command("verify", "回归验证", "Run classification checks")
    s.add_argument("action", choices=("run", "record", "coverage", "sample", "score"))
    s.add_argument("path", nargs="?", help=text("回归用例或 decisions.json", "Test cases or decisions.json"))
    s.add_argument("sample_file", nargs="?", help=text("score 时的标注样本", "Labeled sample for score"))
    s.add_argument("--count", type=int, default=100, help=text("抽样数量", "Sample size"))
    s.add_argument("--seed", type=int, default=0, help=text("抽样随机种子", "Sampling seed"))
    s.add_argument("--root", help=text("record/coverage 的盘根", "Root directory for record or coverage"))
    s.add_argument("--out", help=text("record 或 sample 的输出文件", "Output file for record or sample"))
    s.add_argument("--verbose", action="store_true")
    s.set_defaults(func=cmd_verify)

    s = command("rules", "规则包", "Show, validate, or sync the rule pack")
    s.add_argument("action", choices=("show", "check", "sync"))
    s.add_argument("--file")
    s.add_argument("--url")
    s.set_defaults(func=cmd_rules)

    s = command("ui", "生成决策界面", "Generate the standalone review board")
    s.add_argument("root")
    s.add_argument("--probe")
    s.add_argument("--decisions", help=text("S4 decisions.json，默认读取根目录的阶段产物",
                                            "S4 decisions file; defaults to the root's _organize/decisions.json"))
    s.add_argument("--out")
    s.add_argument("--open", action="store_true")
    s.add_argument("--no-open", action="store_true", help=text("仅生成 HTML，不自动打开浏览器", "Generate HTML without opening a browser"))
    s.add_argument("--lang", choices=languages, default=argparse.SUPPRESS, help=language_help)
    s.add_argument("--allow-system-drive", action="store_true", help=sys_drive_help)
    s.add_argument("--size", action="store_true", help=text("限时统计可见来源的体积", "Measure visible source sizes within a time limit"))
    s.set_defaults(func=cmd_ui)

    args = p.parse_args(argv)
    try:
        return args.func(args)
    except (OSError, ValueError) as exc:
        from safety import SafetyError  # noqa: F401  延迟导入，允许模块缺失

        if isinstance(exc, SafetyError):
            print(f"停止: {exc}", file=sys.stderr)
        else:
            print(f"停止: {type(exc).__name__}；请检查日志并运行 recover",
                  file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.path.insert(0, str(CORE))
    sys.exit(main())
