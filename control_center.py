"""Terminal control center. Login and lifecycle commands are never MCP tools."""

from contextlib import ExitStack
from datetime import timedelta
from pathlib import Path
import json
import shlex
from henubci_mcp.tasks.operations import TASK_TOOLS
import os
import sqlite3
import subprocess
import sys
import shutil
import zipfile
import httpx

from connect import prepare_terminal, session
from server import call_local
from service import VERSION, TOOLS, Problem, diagnostics, dispatch, today
from henubci_mcp.runtime.tool_metrics import DB
from henubci_mcp.tasks.workflows import baseline_folder
from henubci_mcp.runtime.updates import latest, stage, version, REPO, install_dependencies


def tag(icon, label):
    """Keep the label usable on terminals with a limited character set."""
    try:
        icon.encode(getattr(sys.stdout, "encoding", None) or "utf-8")
    except UnicodeEncodeError:
        return label
    return f"{icon} {label}"


def usage(path=DB):
    if path.is_symlink():
        # The optional macOS statistics dashboard shares this one database.
        shared = Path.home().resolve() / "Library/Application Support/HenuBCI-Stats/tool-usage.sqlite3"
        if (
            path != DB
            or path.resolve() != shared
            or not shared.is_file()
            or shared.stat().st_uid != os.getuid()
            or shared.parent.stat().st_mode & 0o077
        ):
            return []
        path = shared
    if not path.is_file():
        return []
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)
    try:
        return db.execute(
            """SELECT tool,sum(n),sum(n*ok)*100.0/sum(n),sum(ms*n)*1.0/sum(n)
                          FROM counts WHERE day>=? GROUP BY tool ORDER BY sum(n) DESC""",
            (str(today() - timedelta(days=6)),),
        ).fetchall()
    finally:
        db.close()


def updates():
    with httpx.Client(timeout=12, trust_env=False) as client:
        tag = latest(client)
        print("GitHub 最新稳定版", tag, f"https://github.com/{REPO}/releases/tag/{tag}")
        if version(tag) <= version(VERSION):
            print("没有更高的稳定版。")
            return
        if input("下载到相邻的新目录并校验、安装依赖？原目录不变。输入 YES 确认：") != "YES":
            return
        target = stage(client, tag, Path.cwd().parent)
        print("已校验并解压至", target)
        uv = shutil.which("uv")
        if not uv:
            print("请在新目录中安装 uv 后运行 uv sync --locked。")
            return
        install_dependencies(uv, target)
        print("已并排安装。退出当前登录后，从新目录重新登录，并将客户端路径指向新目录。")


class Center:
    def __init__(self, demo=False, tasks=False):
        # The interactive local login is one combined bridge.  ``tasks`` stays
        # in the constructor for old callers, but no longer changes the login
        # flow.  Demo data remains read-only by definition.
        self.tasks = not demo
        self.demo = demo
        self.stack = ExitStack()
        self.owned = None
        self.mock = None
        if demo:
            from examples.demo import fixture

            self.mock = fixture()
            self.mock.watch_task(7, True)

    def close(self):
        self.stack.close()
        self.owned = None
        if self.mock:
            self.mock.files.cleanup(logout=True)
            self.mock.client.close()

    def call(self, name, **args):
        raw = dispatch(self.mock, name, args) if self.demo else call_local(name, args)
        if "error" in raw:
            raise Problem(raw["error"])
        if raw.get("localFailure"):
            raw["data"]["version"] = None
        return raw["data"]

    def show(self):
        print("\n  HenuBCI MCP  ·  控制中心   v" + VERSION + ("  【模拟数据】" if self.demo else ""))
        print("─" * 58)
        status = self.call("get_connection_status")
        d = diagnostics(status, proposals=self.tasks)
        state = status["state"]
        label = {
            "connected": "已连接",
            "disconnected": "未登录",
            "expired": "登录已过期",
            "offline": "网站连接失败",
            "forbidden": "权限不足",
            "unavailable": "暂不可用",
        }.get(state, "未知")
        site = (
            "已响应"
            if state in ("connected", "expired", "forbidden")
            else ("连接失败" if state == "offline" else "未确认")
        )
        print(f"  登录状态  {label}    网站  {site}    基础工具  {len(TOOLS)} 项")
        print("  登录程序 ", status.get("version") or "—", "   OCR ", d["ocrEngine"] or "未启用")
        if self.tasks and status.get("taskProposals"):
            print("  统一连接 · 查询和草稿共用本次登录。", "已授权对话布置任务和公告。" if status.get("chatDelegated") else "执行须本人独立确认。")
        if status["connected"]:
            info = self.call("get_cache_status")
            print(
                "  临时预览  %d 个  %.2f MiB    索引  %d 节  %.2f MiB"
                % (
                    info["previewCount"],
                    info["previewBytes"] / 1048576,
                    info.get("indexSections", 0),
                    info.get("indexTextBytes", 0) / 1048576,
                )
            )
        if not self.owned and not self.demo and state != "disconnected":
            print("  登录由另一个窗口管理。切换或退出请回原窗口操作。")
        for msg in d["advice"]:
            print(" ", msg)
        if self.demo:
            print("  示例任务 7、9 · 试试跨任务搜索「实验」或按 b 看简报。")
        print("─" * 58)

    def manage(self, command):
        if self.demo:
            print("演示模式不更改真实登录。")
            return
        if not self.owned and command == "7":
            print("本窗口未持有登录。请在原窗口退出。")
            return
        if self.owned:
            if input("结束本窗口的当前会话？输入 YES 确认：") != "YES":
                return
            if self.tasks:
                try:
                    pending=self.call("list_pending_operations").get("operations",[])
                    if pending and input(f"尚有 {len(pending)} 个待确认草稿，退出将清除本会话草稿与回执。输入 EXIT 继续：")!="EXIT":
                        return
                except Problem:
                    print("无法查询待确认草稿，退出将结束本会话。")
            self.stack.close()
            self.owned = None
            print("已关闭本机连接。")
        if command != "7":
            # Local login is a single bridge for queries and task summaries.
            self.owned = self.stack.enter_context(session())

    def cache(self):
        print(json.dumps(self.call("get_cache_status"), ensure_ascii=False, indent=2))
        action = input("1 清理预览和全文索引   2 重置此账号的变化基线   回车返回：").strip()
        if action == "1" and input("保留下载和变化基线，输入 YES 确认清理预览：") == "YES":
            print(self.call("clear_preview_cache", confirm=True))
        if action == "2":
            if not (self.owned or self.demo):
                raise Problem("请在持有当前账号的控制中心中操作。")
            q = self.mock or self.owned.queries
            if not self.call("get_connection_status")["connected"]:
                raise Problem("请重新登录。")
            folder = baseline_folder(q.files)
            paths = [
                p
                for p in folder.glob("*.json")
                if p.stem.isdecimal() and not p.is_symlink() and p.is_file()
            ]
            if input(f"重置本账号 {len(paths)} 个任务基线？输入 YES 确认：") == "YES":
                for path in paths:
                    path.unlink()
                print("已重置。")

    def perform(self, choice):
        if choice in {"1", "3", "7"}:
            self.manage(choice)
        elif choice == "2":
            self.show()
        elif choice == "4":
            if self.demo:
                print("演示模式不访问 GitHub。")
            else:
                updates()
        elif choice == "5":
            self.cache()
        elif choice == "6":
            rows = [] if self.demo else usage()
            print("本机近七天 · 工具 / 次数 / 调用成功率 / 平均毫秒")
            if not rows:
                print("暂无记录。")
            for tool, n, success, ms in rows:
                if tool in TOOLS or tool in TASK_TOOLS:
                    print(f"{tool:28} {n:5} {success:6.1f}% {ms:9.1f}")
        elif choice == "t" and not self.demo:
            from henubci import main, COMMANDS
            print("任务命令  permissions · actions · create · assign · upload · submit · review · complete · reopen")
            print("管理  edit · deadline · delivery · capacity · cancel · claim · close-claims")
            print("个人  work-add · work-edit · work-delete · course-add · course-edit · course-delete")
            print("消息与组合  read-notices · delete-notices · workflow · pair --quick")
            print("核对  doctor · pair · pending · preview · decide · decline · result · wait · history")
            print("示例  actions 7   |   submit 7 --body '实验已完成'   |   create --help")
            args = shlex.split(input("输入命令，回车返回："))
            if args and args[0] in COMMANDS:
                try:
                    main(args)
                except SystemExit:
                    pass
            elif args:
                print("请输入上方命令。")
        elif choice == "w":
            print(tag("📑", "个人周报草稿"), "【模拟数据】" if self.demo else "【本人】")
            args = {"task_ids": [7]} if self.demo else {}
            if not self.demo:
                if raw := input("周内日期 YYYY-MM-DD（留空本周）：").strip():
                    args["day"] = raw
                if ids := input("任务编号（最多3项，空格分隔，留空仅工作记录）：").split():
                    args["task_ids"] = list(map(int, ids))
            data = self.call("get_weekly_activity", **args)
            print("".join(c for c in data["draft"] if c.isprintable() or c == "\n"))
            print(data["scope"])
            if data["remaining"]:
                print("还有未读数据，请使用个人周报工具核对 remaining。")
        elif choice == "b":
            from henubci_mcp.tasks.watchlist import report_rows, names

            data = self.call("get_personal_briefing")
            print()
            print(tag("📅", "今日简报"), data["day"], "【模拟数据】" if self.demo else "【本人】")
            print("─" * 58)

            def clean(t):
                return "".join(c for c in str(t) if c.isprintable())[:120]

            print(
                tag("📋", "网站工作台 · 课程"),
                data["courseTotal"],
                "节 · 24 小时内截止",
                len(data["deadlines"]["within24h"]),
                "项 · 未读",
                sum(m["unread"] for m in data["unreadByTask"]["messages"]),
                "条",
            )
            for course in data["courses"]:
                print(
                    "  课程",
                    clean(course.get("start")),
                    clean(course["title"]),
                    clean(course.get("location", "")),
                )
            due = data["deadlines"]
            for k, label in [
                ("overdue", "已逾期"),
                ("within24h", "24 小时内截止"),
                ("upcoming", "未来七天截止"),
                ("noDeadline", "无截止时间"),
            ]:
                for t in due[k]:
                    print(
                        " ", label, "#" + str(t["id"]), clean(t["title"]), clean(t.get("deadline") or "")
                    )
            print("  待交", due["totalTodo"], "项 · 待验收", data["reviews"]["total"], "项")
            for msg in data["unreadByTask"]["messages"]:
                print("  未读", msg["unread"], "条", clean(msg["title"]))
            focus, files, weekly = report_rows(data)
            changes = [
                f"#{item['taskId']}  {clean(item.get('title', ''))}  "
                + clean(item.get("issue") or names(item) or "本次检查无变化")
                for item in data["watch"]["items"]
            ]
            watch = ("关注任务变化 · 对比本机上次记录", changes or ["暂无关注"])
            for icon, (heading, lines) in [
                ("📌", focus),
                ("🔔", watch),
                ("📂", files),
                ("📊", weekly),
            ]:
                print()
                print(tag(icon, heading))
                for line in lines:
                    print("   " + clean(line))
            if data["watch"]["nextOffset"] is not None:
                print("  按 8 选择个人简报，续查偏移量", data["watch"]["nextOffset"])
            if not data["complete"]:
                print("有栏目未读全或无法核验，请在查询工具中复查。")
        elif choice == "8":
            from tools.console import main as console_main
            import asyncio

            if self.demo:
                print("下列查询仅使用离线演示数据。")
            asyncio.run(console_main(self.demo, interactive=True))
        elif choice == "9":
            from tools.console import main as console_main
            import asyncio

            asyncio.run(console_main(True, interactive=True))
        else:
            print("请输入菜单编号。")


def main():
    prepare_terminal()
    center = Center("--demo" in sys.argv, "--tasks" in sys.argv)
    initial = "1" if "--login" in sys.argv else "2"
    try:
        while True:
            try:
                if initial:
                    choice, initial = initial, None
                else:
                    print()
                    for row, entries in enumerate([
                        (("🔑", "登录或切换账号"), ("🔄", "刷新连接状态"), ("🔁", "重启并重新登录")),
                        (("📦", "检查版本更新  "), ("📂", "缓存管理    "), ("📊", "本机调用统计")),
                        (("🔒", "退出账号      "), ("🔎", "查询工具    "), ("🧪", "离线体验")),
                    ]):
                        print("    ".join(
                            f"  {row * 3 + col} {tag(*entry)}"
                            for col, entry in enumerate(entries, 1)
                        ))
                    print("  b", tag("📅", "今日简报"), "            w", tag("📑", "个人周报草稿"))
                    if not center.demo:
                        print("  t", tag("📝", "任务操作与确认回执"))
                    print("  0", tag("🚪", "关闭控制中心（同时退出本窗口的登录）"))
                    choice = input("请选择：").strip()
                if choice == "0":
                    if center.owned and center.tasks:
                        center.manage("7")
                        if center.owned:
                            continue
                    break
                center.perform(choice)
                if choice in ("1", "3", "7"):
                    center.show()
            except Problem as exc:
                print(str(exc))
            except (httpx.HTTPError, KeyError, ValueError, zipfile.BadZipFile) as exc:
                from connect import explain_failure
                print(explain_failure(exc))
            except (OSError, sqlite3.Error, subprocess.SubprocessError):
                print("本机操作失败，请检查目录权限、依赖及可用空间。")
    except (KeyboardInterrupt, EOFError):
        print("\n正在关闭本窗口的连接。")
    finally:
        center.close()


if __name__ == "__main__":
    try:
        main()
    except Problem as exc:
        sys.exit(str(exc))
