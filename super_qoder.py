#!/usr/bin/env python
"""super-qoder 命令行入口。

常用：
  python super_qoder.py panel      打开面板（默认）
  python super_qoder.py status     看两个站点今天能不能领
  python super_qoder.py claim      立即领取（幂等）
  python super_qoder.py install    注册每日自动领取任务
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from skq import __version__, api, auth, panel, service, store  # noqa: E402

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - 老版本 Python 没有 reconfigure
        pass

PAD = 12


def _print_status(rows: list) -> None:
    for row in rows:
        head = "%-*s" % (PAD, row["label"])
        if row["status"] in ("claimed", "claimable"):
            print("%s  %s  ｜ 窗口 %s" % (head, row["status_text"], row["window"] or "—"))
        elif row["status"] == "none":
            print("%s  %s" % (head, row["status_text"]))
        else:
            print("%s  %s（%s）" % (head, row["status_text"], row["error"]))
        extra = []
        if row.get("user"):
            extra.append(row["user"])
        if row.get("expires_at"):
            extra.append("登录态至 %s" % str(row["expires_at"])[:16].replace("T", " "))
        if extra:
            print("%s  %s" % (" " * PAD, " ｜ ".join(extra)))


def cmd_status(args) -> int:
    if args.json:
        print(json.dumps(service.state(), ensure_ascii=False, default=str))
        return 0
    rows = [service.site_state(site) for site in auth.SITES]
    _print_status(rows)
    print("\n下次自动领取：%s" % _next_run_text())
    return 0


def _next_run_text() -> str:
    settings = store.load_settings()
    if not settings.get("auto_claim"):
        return "已关闭"
    times = sorted(settings.get("claim_times") or [])
    if not times:
        return "未设置"
    import time as _t
    lt = _t.localtime()
    now_min = lt.tm_hour * 60 + lt.tm_min
    for value in times:
        hh, mm = value.split(":")
        if int(hh) * 60 + int(mm) > now_min + 1:
            return value
    return "%s（明天）" % times[0]


def cmd_claim_accounts(args) -> int:
    """按账号快照逐个切换并领取（每个账号会重启一次客户端，比较慢）。"""
    from skq import accounts as acc

    rows = acc.list_accounts()
    if not rows:
        print("还没有账号快照，先 account bind")
        return 2
    results = []
    for row in rows:
        name = row["name"]
        print("→ 切换到 %s ..." % name)
        try:
            acc.use(name, relaunch=True)
        except Exception as exc:  # noqa: BLE001
            print("  切换失败：%s" % exc)
            results.append({"name": name, "ok": False, "message": str(exc)})
            continue
        try:
            out = service.claim_site(row.get("site") or "cn")
        except Exception as exc:  # noqa: BLE001
            out = {"ok": False, "message": str(exc), "credits": 0}
        out["name"] = name
        results.append(out)
        print("  %s %s" % ("✓" if out.get("ok") else "✗", out.get("message")))
    ok = all(r.get("ok") for r in results)
    return 0 if ok else 1


def cmd_claim(args) -> int:
    sites = [args.site] if args.site else list(auth.SITES)
    if not args.site:
        settings = store.load_settings()
        sites = [s for s in settings.get("sites", list(auth.SITES)) if s in auth.SITES]

    results = [service.claim_site(site) for site in sites]
    if args.quiet:
        for row in results:
            store.log_line(json.dumps(row, ensure_ascii=False, default=str))
        return 0 if all(row.get("ok") for row in results) else 1

    for row in results:
        mark = "✓" if row.get("ok") else "✗"
        print("%s %-12s %s" % (mark, row.get("label") or row.get("site"), row.get("message")))
    return 0 if all(row.get("ok") for row in results) else 1


def cmd_panel(args) -> int:
    if not args.new and panel.open_existing(window=args.window):
        print("面板已在运行，已打开。")
        return 0
    app = panel.Panel()
    url = app.start(open_browser=not args.no_browser, window=args.window)
    print("super-qoder 面板已启动：%s" % url)
    print("按 Ctrl+C 结束。")
    app.serve_forever()
    return 0


def cmd_tray(args) -> int:
    from skq import tray

    argv = []
    if args.open:
        argv.append("--open")
    if args.test:
        argv.append("--test")
    return tray.main(argv)


def cmd_doctor(args) -> int:
    print("super-qoder %s" % __version__)
    print("Python      %s" % sys.version.split()[0])
    try:
        import cryptography  # noqa: F401
        print("cryptography 已安装（%s）" % cryptography.__version__)
    except ImportError:
        print("cryptography 未安装 —— 将使用系统 CNG 解密，通常也能工作")

    ok = True
    for site, meta in auth.SITES.items():
        print("\n[%s]" % meta["label"])
        try:
            session = auth.load_session(site)
        except auth.AuthError as exc:
            print("  登录态  ✗ %s" % exc)
            ok = False
            continue
        print("  目录    %s" % session["dir"])
        print("  登录态  ✓ 有效期至 %s%s" % (
            str(session.get("expires_at") or "未知")[:19].replace("T", " "),
            "" if not auth.token_expired(session) else "（已过期）",
        ))
        try:
            info = api.analyze(api.campaigns(session))
        except api.ApiError as exc:
            print("  接口    ✗ %s" % exc)
            ok = False
            continue
        print("  接口    ✓ 活动 %d 个，可领 %s，已领 %s" % (
            info["campaigns"], info["claimable_credits"], info["claimed_credits"]))
    print("\n结论：%s" % ("一切正常" if ok else "有项目需要处理，见上面 ✗"))
    return 0 if ok else 1


def _run_ps1(name: str, extra: list | None = None) -> int:
    script = ROOT / name
    if not script.is_file():
        print("找不到 %s" % script)
        return 2
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
    cmd.extend(extra or [])
    return subprocess.call(cmd)


def cmd_install(args) -> int:
    return _run_ps1("install.ps1", ["-DryRun"] if getattr(args, "dry_run", False) else [])


def cmd_uninstall(args) -> int:
    return _run_ps1("uninstall.ps1", ["-All"] if getattr(args, "all", False) else [])


def cmd_inject(args) -> int:
    from skq import inject as inject_mod

    if args.list:
        for key, meta in inject_mod.SITES.items():
            exe = inject_mod.find_executable(key)
            print("%-8s %-10s 端口 %-5s %s" % (
                key, meta["label"], meta["port"],
                str(exe) if exe else "（未安装）"))
        return 0

    sites = [args.site] if args.site else list(inject_mod.SITES)
    code = 0
    for site in sites:
        if site not in inject_mod.SITES:
            print("未知目标：%s（可用：%s）" % (site, ", ".join(inject_mod.SITES)))
            return 2
        if not inject_mod.find_executable(site):
            if args.site:
                print("%s 未安装：%s" % (inject_mod.SITES[site]["label"], site))
                code = 2
            continue
        try:
            result = inject_mod.inject(
                site,
                relaunch=not args.no_relaunch,
                port=args.port if args.site else None,
            )
        except Exception as exc:  # noqa: BLE001
            print("%s 注入失败：%s" % (inject_mod.SITES[site]["label"], exc))
            code = 1
            continue
        note = "（已重启客户端）" if result["relaunched"] else ""
        print("%s 注入%s：端口 %d，面板 %d，挂载=%s"
              % (result["label"], note, result["port"], result["panel_port"], result["mounted"]))
        if not result["mounted"]:
            code = 1
    return code


def cmd_account(args) -> int:
    from skq import accounts as acc

    action = args.action
    try:
        if action == "list":
            rows = acc.list_accounts()
            if not rows:
                print("还没有任何账号快照。用 account bind <名字> 备份当前登录态。")
                return 0
            for row in rows:
                print("%-16s %-8s %s  %s" % (
                    row["name"], row["label"] or row["site"],
                    time.strftime("%m-%d %H:%M", time.localtime(row["created"] or 0)),
                    row["source"] or ""))
            return 0
        if action == "bind":
            print(acc.bind(args.name, args.site or "cn"))
            return 0
        if action == "use":
            print(acc.use(args.name, relaunch=not args.no_relaunch))
            return 0
        if action == "unbind":
            print("已删除" if acc.unbind(args.name) else "没有这个快照")
            return 0
        if action == "export":
            password = args.password or os.environ.get("SUPER_QODER_EXPORT_PASSWORD") or ""
            print(acc.export_file(args.path, password))
            return 0
        if action == "import":
            print(acc.import_file(args.path, args.password or ""))
            return 0
    except Exception as exc:  # noqa: BLE001
        print("失败：%s" % exc)
        return 1
    print("未知操作：%s" % action)
    return 2


def cmd_sessions(args) -> int:
    from skq import sessions as sess

    try:
        if args.action == "list":
            rows = sess.list_sessions(args.site or "cn", args.limit)
            for row in rows:
                print("%-10s %-30s %4d msg" % (row["id"][:8], row["title"][:30], row["messages"]))
            return 0
        if args.action == "export":
            out = sess.export_to_file(args.name, args.path or ("session-%s.json" % args.name[:8]), args.site or "cn")
            print(out)
            return 0
    except Exception as exc:  # noqa: BLE001
        print("失败：%s" % exc)
        return 1
    print("未知操作")
    return 2


def cmd_awake(args) -> int:
    from skq import power

    if args.state:
        power.set_keep_awake(args.state == "on")
    print("防休眠：%s" % ("开启" if power.status()["keep_awake"] else "关闭"))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="super-qoder", description="Qoder 每日 Credits 自动领取")
    parser.add_argument("--version", action="version", version="super-qoder %s" % __version__)
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("panel", help="打开本地面板")
    p.add_argument("--new", action="store_true", help="强制新开一个面板实例")
    p.add_argument("--no-browser", action="store_true", help="不自动打开界面")
    p.add_argument("--window", action="store_true", help="用应用模式开独立小窗")
    p.set_defaults(func=cmd_panel)

    p = sub.add_parser("tray", help="常驻托盘（开机自启、右键领取）")
    p.add_argument("--open", action="store_true", help="启动后立即打开面板")
    p.add_argument("--test", action="store_true", help="自检托盘能否注册，2 秒后自动退出")
    p.set_defaults(func=cmd_tray)

    p = sub.add_parser("inject", help="把面板注入 Qoder 桌面端窗口")
    p.add_argument("--site", help="只处理某个目标（见 --list）")
    p.add_argument("--list", action="store_true", help="列出可注入的目标及其安装状态")
    p.add_argument("--no-relaunch", action="store_true", help="不重启客户端（已在调试端口上运行时用）")
    p.add_argument("--port", type=int, help="指定调试端口")
    p.set_defaults(func=cmd_inject)

    p = sub.add_parser("status", help="查看两个站点的领取状态")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("claim", help="立即领取（幂等）")
    p.add_argument("--site", choices=["cn", "global"], help="只领某个站点")
    p.add_argument("--quiet", action="store_true", help="静默写日志（计划任务用）")
    p.add_argument("--accounts", action="store_true", help="按账号快照逐个切换领取（每个账号会重启客户端）")
    p.set_defaults(func=lambda a: cmd_claim_accounts(a) if getattr(a, "accounts", False) else cmd_claim(a))

    p = sub.add_parser("doctor", help="自检登录态与接口")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("account", help="多账号快照：bind / use / list / unbind / export / import")
    p.add_argument("action", choices=["list", "bind", "use", "unbind", "export", "import"])
    p.add_argument("name", nargs="?", default="", help="账号备注名")
    p.add_argument("--site", choices=["cn", "global"], help="站点（bind 时用）")
    p.add_argument("--path", help="导入/导出文件路径")
    p.add_argument("--password", help="导入/导出密码")
    p.add_argument("--no-relaunch", action="store_true", help="切换后不重启客户端")
    p.set_defaults(func=cmd_account)

    p = sub.add_parser("sessions", help="会话列表 / 导出（只读）")
    p.add_argument("action", choices=["list", "export"])
    p.add_argument("name", nargs="?", default="", help="会话 id")
    p.add_argument("--site", choices=["cn", "global"])
    p.add_argument("--path", help="导出文件路径")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_sessions)

    p = sub.add_parser("awake", help="防休眠开关")
    p.add_argument("state", nargs="?", choices=["on", "off"], help="on / off")
    p.set_defaults(func=cmd_awake)

    p = sub.add_parser("install", help="注册每日自动领取任务")
    p.add_argument("--dry-run", action="store_true", help="只打印将要做的事，不改系统")
    p.set_defaults(func=cmd_install)

    p = sub.add_parser("uninstall", help="移除自动领取任务")
    p.add_argument("--all", action="store_true", help="同时删除数据目录")
    p.set_defaults(func=cmd_uninstall)

    return parser


def main(argv: list | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        args = parser.parse_args(["panel"])
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
