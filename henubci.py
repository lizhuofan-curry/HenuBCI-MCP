"""Terminal queries and independent interactive approvals."""

import argparse
import json
import os
import sys
import shutil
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

from henubci_mcp.runtime.cli_options import query_options
from henubci_mcp.runtime.clients import CLIENTS, render
from henubci_mcp.runtime.catalog import BUSINESS, COMMANDS, EXTRA, LOCAL_EFFECTS, PROFILE_HELP, selected as profile_tools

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
    parser.add_argument("--demo", action="store_true", help="只在隔离模拟数据中查询")
    sub = parser.add_subparsers(required=True, dest="command")
    login = sub.add_parser("login", help="保持统一登录，查询与任务摘要共用一个连接")
    login.add_argument(
        "--tasks", action="store_true", help="兼容旧命令，统一登录已默认启用"
    )
    for local in ("catalog", "config"):
        p = sub.add_parser(local, help="查看工具目录" if local == "catalog" else "只打印配置，不写入客户端")
        view = p.add_mutually_exclusive_group()
        view.add_argument("--profile", help=PROFILE_HELP)
        view.add_argument("--dynamic", action="store_true", help="按会话发现并切换工具分组")
        p.add_argument("--tasks", action="store_true")
        p.add_argument("--json", action="store_true")
        if local == "config":
            output = p.add_mutually_exclusive_group()
            output.add_argument("--format", choices=("toml", "json"))
            output.add_argument("--client", choices=CLIENTS, help="按客户端打印配置，不写入文件。DSH 生成独立的 --patch 内容。")
    for cmd, tool in COMMANDS.items():
        p = sub.add_parser(cmd, help=tool, allow_abbrev=False,
                           description=TOOLS[tool].__doc__ if cmd in EXTRA else tool)
        p.add_argument("--json", action="store_true")
        if cmd in EXTRA:
            query_options(p, TOOLS[tool])
            if cmd == "report":
                p.add_argument("--markdown", action="store_true")
            continue
        if cmd in ("tasks", "task"):
            p.add_argument("--section", choices=("todo", "due", "review"))
        if cmd in ("tasks", "task", "today"):
            p.add_argument("--offset", type=int)
        if cmd == "task":
            p.add_argument("--round-id", type=int)
            p.add_argument("--before", type=int)
        if cmd in ("task", "actions", "handoff") or (
            cmd not in BUSINESS
            and tool.startswith("prepare_")
            and cmd not in ("create", "upload", "group", "import-schedule")
        ):
            p.add_argument("task_id", type=int)
        if cmd in ("preview", "result", "wait", "decide", "decline", "chat-decide"):
            p.add_argument("operation_id")
        if cmd == "chat-decide":
            p.add_argument("decision", choices=("accept", "decline", "cancel"))
        if tool.startswith("prepare_") and cmd != "upload":
            p.add_argument("--request-id", help="同一预览重试复用相同 UUID")
        if cmd == "pair":
            mode = p.add_mutually_exclusive_group()
            mode.add_argument(
                "--match", action="store_true",
                help="独立登录后双窗口比对，免抄配对码，仅支持布置、分工、提交、验收",
            )
            mode.add_argument(
                "--inline", action="store_true",
                help="配对后在对话内选择布置、分工、提交及验收决定，不自动执行",
            )
            mode.add_argument(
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
            p.add_argument("--profile", help=PROFILE_HELP)
            p.add_argument("--tasks", action="store_true", help="核对任务预览授权和站点能力")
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
            p.add_argument("--cursor")
            p.add_argument("--before-task", type=int)
            p.add_argument("--ocr", choices=("off","auto","force"))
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
            group = p.add_mutually_exclusive_group()
            group.add_argument("--week", type=int)
            group.add_argument("--day")
        if cmd == "metrics":
            p.add_argument("--top", type=int, default=15, help="高频工具数量上限，默认 15")
            p.add_argument("--db", help="指定本地统计 SQLite 文件路径")
    args = vars(parser.parse_args(argv))
    cmd = args.pop("command")
    if not args["demo"]:
        args.pop("demo")
    elif cmd not in ("catalog", "config", "metrics") and (COMMANDS.get(cmd) not in TOOLS or COMMANDS.get(cmd) in LOCAL_EFFECTS):
        parser.error("演示只支持无本机副作用的查询，不能登录、配对或办理业务。")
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


def local_info(cmd, args, demo):
    from henubci_mcp.tasks.interactive import INTERACTIVE
    profile, tasks = args["profile"], args["tasks"]
    if demo and tasks:
        raise Problem("模拟模式不能启用任务操作。")
    try:
        visible = profile_tools(profile, tasks)
    except ValueError as exc:
        raise Problem(str(exc)) from exc
    if cmd == "catalog" and args.get("dynamic"):
        from henubci_mcp.runtime.discovery import CORE, CONTROLS, groups_for
        print(json.dumps({"initial": sorted(CORE | CONTROLS),
                          "groups": {key: sorted(names | CORE | CONTROLS)
                                     for key, (_, names) in groups_for(tasks).items()}},
                         ensure_ascii=False, indent=2))
        return
    if cmd == "catalog":
        names = list(TOOLS) + (list(TASK_TOOLS) + list(INTERACTIVE) if tasks else [])
        mapping = {v: k for k, v in COMMANDS.items()}
        mapping.update(get_confirmation_status="当前 AI 会话内查询",
                       disconnect_confirmation_client="当前 AI 会话内解除或配对窗口 Ctrl+C",
                       pair_confirmation_client="pair", request_task_confirmation="decide / decline",
                       request_attachment_upload="upload --file", request_attachment_cleanup="cleanup-file",
                       request_henu_sync="henu-sync")
        rows = [{"tool": n, "cli": mapping[n], "localEffect": n in LOCAL_EFFECTS}
                for n in names if visible is None or n in visible]
        print(json.dumps({"count": len(rows), "tools": rows}, ensure_ascii=False, indent=2))
        return
    try:
        print(render(Path(__file__).resolve().parent, client=args["client"],
                     format=args["format"], machine=args["json"], demo=demo,
                     tasks=tasks, dynamic=args["dynamic"], profile=profile))
    except ValueError as exc:
        raise Problem(str(exc)) from exc


def main(argv):
    cmd, args = parse(argv)
    demo = args.pop("demo", False)
    if cmd in ("config", "catalog"):
        local_info(cmd, args, demo)
        return 0
    if cmd == "metrics":
        from henubci_mcp.runtime.tool_metrics import format_usage_report, usage_report
        report = usage_report(db_path=args.get("db"), top_n=args["top"])
        if args["json"]:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(format_usage_report(report))
        return 0
    if cmd == "login":
        prepare_terminal()
        with session(tasks=True):
            threading.Event().wait()
        return 0
    machine = args.pop("json")
    if demo:
        from examples.demo import fixture
        from service import dispatch
        mock = fixture()

    def query(name, kwargs):
        return dispatch(mock, name, kwargs) if demo else call_local(name, kwargs)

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
        if cmd == "pair" and args.get("match"):
            try:
                from henubci_mcp.ui import pair_match  # noqa: F401
            except ImportError:
                raise Problem("双窗口核对需要 desktop 组件，请安装组件或使用 pair --inline。") from None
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
                    serve_pair(approver, quick=args.get("quick", False), inline=args.get("inline", False),
                               match=args.get("match", False))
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

        profile = args.get("profile")
        if args["tasks"] and demo:
            raise Problem("模拟模式不可检查任务授权。")
        try:
            profile_tools(profile, args["tasks"])
        except ValueError as exc:
            raise Problem(str(exc)) from exc
        probe = query("get_connection_status", {})
        status = probe.get("data") or {"connected": False, "state": "unavailable"}
        expected = args["tasks"] or (not profile and bool(status.get("taskProposals")))
        data = diagnostics(status, args.get("client_tool_count"), expected, profile)
        data["environment"] = {"python": sys.version.split()[0], "uv": bool(shutil.which("uv")),
                               "virtualenv": sys.prefix != sys.base_prefix,
                               "privateDirectory": not bool(Path(__file__).resolve().parent.stat().st_mode & 0o077)}
        if args["tasks"] and status.get("taskProposals") and status.get("connected") and status.get("version") == VERSION:
            rights = query("get_my_permissions", {}).get("data") or {}
            data["siteFeatures"] = {key: rights[key] for key in ("personalWrites", "workflowLimit") if key in rights}
            if not rights:
                data["advice"].append("站点权限不可核验。请检查站点版本及授权。")
            elif "workflowLimit" not in rights:
                data["advice"].append("站点未声明组合能力，保持单项操作。")
        response = {"data": data}
    elif cmd == "wait":
        try:
            response = {
                "data": wait_result(call_local, args["operation_id"], args["seconds"])
            }
        except ValueError as exc:
            raise Problem(str(exc)) from exc
    else:
        response = query(
            COMMANDS[cmd],
            {
                k: v
                for k, v in args.items()
                if v is not None
                or (cmd in ("reopen", "deadline") and k == "deadline")
                or (cmd == "capacity" and k == "capacity")
            },
        )
    if demo:
        if "error" in response:
            response["source"] = "模拟数据"
        else:
            response["data"] = {**response["data"], "source": "模拟数据"}
        if not machine:
            print("【模拟数据】")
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
        if data.get("chatConfirmation"):
            print(clean(data["chatConfirmation"]))
        if data.get("notice"):
            print(clean(data["notice"]))
        if data.get("confirmationUrl"):
            print(data["confirmationUrl"])
        if data["state"] == "pending":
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
