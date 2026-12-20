"""Terminal client for the existing local bridge, never a confirmation channel."""

import argparse
import json
import os
from pathlib import Path
import sys
import threading
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from connect import prepare_terminal, session
from henubci_mcp.attachments.local_files import Problem
import httpx
from server import call_local
from service import VERSION, TOOLS
from henubci_mcp.tasks.operations import TASK_TOOLS

COMMANDS = {
    "permissions": "get_my_permissions",
    "actions": "get_task_actions",
    "create": "prepare_create_task",
    "assign": "prepare_assign_task",
    "submit": "prepare_submit_result",
    "review": "prepare_review_result",
    "complete": "prepare_complete_task",
    "reopen": "prepare_reopen_task",
    "upload": "prepare_attachment_upload",
    "preview": "get_operation_preview",
    "result": "get_operation_status",
    "status": "get_connection_status",
    "tasks": "list_tasks",
    "task": "get_task_detail",
    "today": "get_personal_briefing",
    "weekly": "get_weekly_activity",
    "schedule": "get_week_schedule",
    "search": "search_all_attachments",
    "members": "search_members",
}


def deadline(text):
    tz = ZoneInfo("Asia/Shanghai")
    for prefix, offset in (("今天", 0), ("明天", 1), ("后天", 2)):
        if text.startswith(prefix):
            text = (
                str(datetime.now(tz).date() + timedelta(days=offset))
                + " "
                + text[len(prefix) :].strip()
            )
            break
    if not any(c in text for c in ("T", " ")) or ":" not in text:
        raise argparse.ArgumentTypeError("请输入明确日期和时间，如 明天 18:00")
    try:
        d = datetime.fromisoformat(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("日期时间格式无效") from exc
    return (d if d.tzinfo else d.replace(tzinfo=tz)).isoformat()


def parse(argv):
    parser = argparse.ArgumentParser(
        prog="henubci", description="HenuBCI 本机客户端 · 网站逐项确认任务操作"
    )
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(required=True, dest="command")
    login = sub.add_parser("login", help="保持登录，默认只读")
    login.add_argument(
        "--tasks", action="store_true", help="允许生成任务预览，不能确认"
    )
    for cmd, tool in COMMANDS.items():
        p = sub.add_parser(cmd, help=tool)
        p.add_argument("--json", action="store_true")
        if cmd in ("task", "actions", "assign", "submit", "review", "complete", "reopen"):
            p.add_argument("task_id", type=int)
        if cmd in ("preview", "result"):
            p.add_argument("operation_id")
        if cmd in ("create", "assign", "submit", "review", "complete", "reopen"):
            p.add_argument("--request-id", help="同一预览重试复用相同 UUID")
        if cmd == "reopen":
            when = p.add_mutually_exclusive_group(required=True)
            when.add_argument("--deadline", type=deadline, help="新一轮截止时间，默认北京时间")
            when.add_argument("--no-deadline", dest="deadline", action="store_const", const=None,
                              help="新一轮不设截止时间")
            p.add_argument("--claims-open", action="store_true", help="恢复公告领取，仅公告任务可用")
        if cmd == "create":
            p.add_argument("--title", required=True)
            p.add_argument("--description", required=True)
            p.add_argument("--deadline", type=deadline)
            p.add_argument(
                "--delivery", choices=["shared", "individual"], default="individual"
            )
            p.add_argument(
                "--kind", choices=["announcement", "assigned"], default="assigned"
            )
        if cmd in ("create", "assign"):
            p.add_argument(
                "--members",
                dest="member_ids",
                type=int,
                nargs="*",
                required=True,
                help="完整直接成员编号",
            )
            p.add_argument(
                "--groups",
                dest="group_ids",
                type=int,
                nargs="*",
                default=[],
                required=cmd == "assign",
                help="完整小组编号，空选项清空",
            )
            p.add_argument(
                "--assignment",
                action="append",
                help="个人分工，格式为 编号=内容，可重复",
            )
            p.add_argument("--clear-assignments", action="store_true")
        if cmd in ("create", "submit"):
            p.add_argument(
                "--file-id",
                dest="file_ids",
                action="append",
                help="网站上传后返回的编号",
            )
        if cmd == "submit":
            p.add_argument("--body", default="")
            p.add_argument("--link", dest="links", action="append")
        if cmd == "review":
            p.add_argument("submission_id", type=int)
            p.add_argument("decision", choices=["approve", "return"])
            p.add_argument("--reason", default="")
        if cmd == "weekly":
            p.add_argument("--day")
            p.add_argument("--markdown", action="store_true")
        if cmd == "search":
            p.add_argument("keyword")
        if cmd in ("search", "weekly"):
            p.add_argument(
                "--tasks",
                dest="task_ids",
                nargs="+",
                type=int,
                required=cmd == "search",
            )
        if cmd == "members":
            p.add_argument("name")
        if cmd == "schedule":
            p.add_argument("--week", type=int)
    args = vars(parser.parse_args(argv))
    cmd = args.pop("command")
    if "assignment" in args:
        clear = args.pop("clear_assignments")
        values = args.pop("assignment")
        if values and clear:
            parser.error("不能同时清空和指定个人分工")
        if values or clear:
            try:
                args["assignments"] = [
                    {"member_id": int(n), "description": v}
                    for n, v in (item.split("=", 1) for item in values or [])
                ]
            except ValueError:
                parser.error("个人分工需写成 编号=内容")
    return cmd, args


def clean(text):
    return "".join(c for c in text if c.isprintable() or c == "\n")


def main(argv):
    cmd, args = parse(argv)
    if cmd == "login":
        prepare_terminal()
        with session(tasks=args["tasks"]):
            threading.Event().wait()
        return 0
    machine = args.pop("json")
    markdown = args.pop("markdown", False)
    response = call_local(
        COMMANDS[cmd], {k: v for k, v in args.items() if v is not None or (cmd == "reopen" and k == "deadline")}
    )
    if "error" in response:
        if machine:
            print(json.dumps(response, ensure_ascii=False))
        else:
            print(clean(response["error"]), file=sys.stderr)
        return 1
    data = response["data"]
    if machine:
        print(json.dumps(data, ensure_ascii=False))
    elif markdown:
        print("# " + clean(data["draft"]))
        if data["remaining"]:
            print("\n> 数据未读全。请用 --json 查看 remaining。")
    elif cmd == "status":
        print(
            "HenuBCI", data.get("version"), data["state"], "·", len(TOOLS), "项基础工具"
        )
        if data.get("taskProposals"):
            print(
                f"登录端已开启 {len(TASK_TOOLS)} 项任务工具，请用 permissions 核验网站权限。"
            )
        else:
            print("登录端未开启任务预览。")
    elif "operationId" in data:
        state = {
            "pending": "⏳ 等待本人确认",
            "done": "✅ 已执行",
            "expired": "已过期",
            "declined": "已拒绝",
        }[data["state"]]
        print(state, data["operationId"])
        print(
            clean(
                json.dumps(
                    data.get("preview", data.get("result")),
                    ensure_ascii=False,
                    indent=2,
                )
            )
        )
        if data.get("confirmationUrl"):
            print(clean(data["notice"]), data["confirmationUrl"], sep="\n")
            print("查询回执  ./henubci.command result", data["operationId"])
    else:
        print(clean(json.dumps(data, ensure_ascii=False, indent=2)))
    return 0 if cmd != "status" or data["connected"] else 1


if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parent)
    try:
        sys.exit(main(sys.argv[1:]))
    except (EOFError, KeyboardInterrupt):
        sys.exit(130)
    except Problem as exc:
        sys.exit(str(exc))
    except (OSError, RuntimeError, httpx.HTTPError):
        sys.exit("本机服务启动失败，请检查已有登录和目录权限。")
