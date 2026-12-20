"""Terminal queries and independent interactive approvals."""

import argparse
import json
import os
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from connect import prepare_terminal, session
from henubci_mcp.attachments.local_files import Problem
from henubci_mcp.tasks.operations import TASK_TOOLS
from server import call_local
from service import TOOLS, VERSION

BUSINESS = {
    "work-add": "prepare_create_work",
    "work-edit": "prepare_update_work",
    "work-delete": "prepare_delete_work",
    "course-add": "prepare_create_course",
    "course-edit": "prepare_update_course",
    "course-delete": "prepare_delete_course",
    "read-notices": "prepare_read_notifications",
    "delete-notices": "prepare_delete_notifications",
    "workflow": "prepare_workflow",
}

COMMANDS = {
    "groups": "list_project_groups",
    "group": "prepare_group_change",
    "import-schedule": "prepare_schedule_import",
    "replace": "prepare_replace_task",
    "files": "list_unbound_attachments",
    "cleanup-file": "清理本人的一份未关联附件",
    "henu-sync": "独立终端拉取教务课表并生成整表草稿",
    **BUSINESS,
    "edit": "prepare_edit_task",
    "deadline": "prepare_change_deadline",
    "delivery": "prepare_change_delivery",
    "capacity": "prepare_set_capacity",
    "claim": "prepare_claim_task",
    "close-claims": "prepare_close_claims",
    "cancel": "prepare_cancel_task",
    "pending": "list_pending_operations",
    "history": "get_operation_history",
    "wait": "wait_operation_result",
    "pair": "配对当前可信 AI 客户端",
    "decide": "独立登录并确认一项草稿",
    "decline": "拒绝一项草稿",
    "doctor": "diagnose_connection",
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
        prog="henubci", description="HenuBCI 本机客户端 · 本人逐项确认任务操作"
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
        if cmd in ("task", "actions") or (
            cmd not in BUSINESS
            and tool.startswith("prepare_")
            and cmd not in ("create", "upload", "group", "import-schedule")
        ):
            p.add_argument("task_id", type=int)
        if cmd in ("preview", "result", "wait", "decide", "decline"):
            p.add_argument("operation_id")
        if tool.startswith("prepare_") and cmd != "upload":
            p.add_argument("--request-id", help="同一预览重试复用相同 UUID")
        if cmd == "pair":
            p.add_argument(
                "--quick",
                action="store_true",
                help="只对新增本人工作记录及标记已读简化确认",
            )
        if cmd in BUSINESS:
            if cmd.endswith(("-edit", "-delete")):
                p.add_argument(
                    "record_id" if cmd.startswith("work") else "course_id", type=int
                )
            if cmd.endswith("-notices"):
                p.add_argument("ids", nargs="+", type=int)
            elif not cmd.endswith("-delete"):
                key = (
                    "steps"
                    if cmd == "workflow"
                    else ("record" if cmd.startswith("work") else "course")
                )
                p.add_argument(
                    "--" + key,
                    required=True,
                    type=json.loads,
                    help="JSON 参数，字段见 docs/BUSINESS.md",
                )
        if cmd in ("group", "replace", "import-schedule"):
            key = {"group": "change", "replace": "task", "import-schedule": "courses"}[
                cmd
            ]
            p.add_argument("--" + key, required=True, type=json.loads)
        if cmd == "cleanup-file":
            p.add_argument("file_id")
        if cmd == "doctor":
            p.add_argument("--client-tool-count", type=int)
        if cmd == "wait":
            p.add_argument("--seconds", type=int, choices=range(21), default=10)
        if cmd in ("history", "files"):
            p.add_argument("--offset", type=int, default=0)
        if cmd in ("upload", "submit", "create"):
            p.add_argument(
                "--file", action="append", help="本人交互式选择，上传后返回编号"
            )
        if cmd == "edit":
            p.add_argument("--title")
            p.add_argument("--description")
        if cmd == "delivery":
            p.add_argument("delivery", choices=["individual", "shared"])
        if cmd == "capacity":
            group = p.add_mutually_exclusive_group(required=True)
            group.add_argument("--limit", type=int, dest="capacity")
            group.add_argument(
                "--unlimited", dest="capacity", action="store_const", const=None
            )
        if cmd in ("reopen", "deadline"):
            when = p.add_mutually_exclusive_group(required=True)
            when.add_argument(
                "--deadline", type=deadline, help="新一轮截止时间，默认北京时间"
            )
            when.add_argument(
                "--no-deadline",
                dest="deadline",
                action="store_const",
                const=None,
                help="新一轮不设截止时间",
            )
            if cmd == "reopen":
                p.add_argument(
                    "--claims-open",
                    action="store_true",
                    help="恢复公告领取，仅公告任务可用",
                )
        if cmd == "create":
            p.add_argument("--capacity", type=int)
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
    from henubci_mcp.tasks.approval import (
        independent,
        serve_pair,
        terminal_decision,
        terminal_upload,
    )
    from henubci_mcp.tasks.interactive import INTERACTIVE, wait_result

    files = args.pop("file", None)
    if cmd in ("pair", "decide", "decline", "cleanup-file", "henu-sync") or files:
        if machine:
            raise Problem("本人操作仅支持交互式终端，不接受管道和 --json。")
        if files and len(files) + len(args.get("file_ids") or []) > 5:
            raise Problem("一次最多关联五个附件。")
        if files and cmd == "submit":
            from henubci_mcp.tasks.approval import source

            if (
                source(call_local, "get_task_actions", task_id=args["task_id"]).get(
                    "canSubmit"
                )
                is not True
            ):
                raise Problem("当前不能提交，未上传。")
        with independent(call_local) as approver:
            if cmd == "cleanup-file":
                from henubci_mcp.tasks.approval import display

                view, finish = approver.cleanup(args["file_id"])
                print(display(view))
                if (
                    input("请输入 删除 和空格及文件编号末 6 位：").strip()
                    != "删除 " + args["file_id"][-6:]
                ):
                    raise Problem("未删除。")
                print(finish("accept"))
                return 0
            if cmd == "henu-sync":
                draft = approver.sync()
                print(
                    "教务同步预览已生成，请用 decide 独立确认，编号",
                    draft["operationId"],
                )
                return 0
            if cmd == "pair":
                try:
                    serve_pair(approver, quick=args.get("quick", False))
                except KeyboardInterrupt:
                    print("已解除配对。")
                return 0
            if cmd in ("decide", "decline"):
                print(
                    clean(
                        json.dumps(
                            terminal_decision(
                                approver, args["operation_id"], cmd == "decline"
                            ),
                            ensure_ascii=False,
                            indent=2,
                        )
                    )
                )
                return 0
            for path in files:
                selected = Path(path).expanduser()
                if not selected.is_absolute():
                    selected = (
                        Path(os.environ.get("HENUBCI_CALL_DIR", os.getcwd())) / selected
                    )
                entry = terminal_upload(approver, selected)
                print("上传成功，尚未关联", entry["id"])
                args["file_ids"] = (args.get("file_ids") or []) + [entry["id"]]
            if cmd == "upload":
                return 0
    if cmd == "doctor":
        from service import diagnostics

        probe = call_local("get_connection_status", {})
        status = probe.get("data") or {"connected": False, "state": "unavailable"}
        response = {
            "data": diagnostics(
                status, args.get("client_tool_count"), bool(status.get("taskProposals"))
            )
        }
    elif cmd == "wait":
        try:
            response = {
                "data": wait_result(call_local, args["operation_id"], args["seconds"])
            }
        except ValueError as exc:
            raise Problem(str(exc)) from exc
    else:
        response = call_local(
            COMMANDS[cmd],
            {
                k: v
                for k, v in args.items()
                if v is not None
                or (cmd in ("reopen", "deadline") and k == "deadline")
                or (cmd == "capacity" and k == "capacity")
            },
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
                f"登录端已开启 {len(TASK_TOOLS) + len(INTERACTIVE)} 项任务工具，请用 permissions 核验网站权限。"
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
    os.environ.setdefault("HENUBCI_CALL_DIR", os.getcwd())
    os.chdir(Path(__file__).resolve().parent)
    try:
        sys.exit(main(sys.argv[1:]))
    except (EOFError, KeyboardInterrupt):
        sys.exit(130)
    except Problem as exc:
        sys.exit(str(exc))
    except (OSError, RuntimeError, httpx.HTTPError):
        sys.exit("本机服务启动失败，请检查已有登录和目录权限。")
