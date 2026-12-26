"""Concise human-readable MCP content, keeping the structured result intact."""
from datetime import datetime, timedelta, timezone

from mcp.server.fastmcp import FastMCP
from mcp.types import TextContent

from .summary import _text

BJ = timezone(timedelta(hours=8))
SECTIONS = {"todo": "待交任务", "due": "未来 24 小时到期的任务", "review": "待我验收的成果"}


def _deadline(value):
    if value is None:
        return "未设截止时间"
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo:
            return stamp.astimezone(BJ).strftime("%Y-%m-%d %H:%M 截止")
    except (TypeError, ValueError, OverflowError):
        pass
    return "截止时间待核对"


def _courses(data, offset):
    rows = data["courses"]
    if not isinstance(rows, list) or (not rows and data.get("nextOffset") is not None):
        raise ValueError
    if not rows:
        return ["📅 本页没有更多课程。" if offset else f"📅 {data['day']} 课表中没有课程。"]
    lines = [f"📅 {data['day']} · " + ("本页 " if offset or data.get("nextOffset") is not None else "") + f"{len(rows)} 节课"]
    for row in sorted(rows, key=lambda x: x.get("start") or "99"):
        time = "时间待核对"
        end = row.get("end") or row.get("finish")
        if row.get("start") and end:
            time = _text(row["start"], 8) + "–" + _text(end, 8)
        title = _text(row.get("title") or row.get("name")) or "课程名待核对"
        location = _text(row.get("location")) or "未提供地点"
        lines.append(f"- {time}　{title} · {location}")
    return lines


def _week(data):
    days = data["days"]
    if not days or any(not isinstance(d["courses"], list) for d in days):
        raise ValueError
    count = sum(len(day["courses"]) for day in days)
    if count != data["courseCount"]:
        raise ValueError
    lines = [f"📅 第 {data['week']} 周 · {days[0]['day']} 至 {days[-1]['day']} · 共 {count} 节课"]
    for day in days:
        if day["courses"]:
            weekday = "一二三四五六日"[day["weekday"] - 1]
            lines.append(f"\n周{weekday} · {day['day']}")
            lines.extend(_courses(day, 0)[1:])
    return lines


def _briefing(data):
    lines = [f"📌 {data['day']} · 今日简报"]
    due = data["deadlines"]
    lines.append(f"待交 {due['totalTodo']} 项 · 待验收 {data['reviews']['total']} 项")
    labels = {"overdue": "已逾期", "within24h": "24 小时内到期", "review": "待验收"}
    priorities = data["priorities"]
    for item in priorities[:3]:
        lines.append(f"- {labels[item['action']]} · {_text(item['title'])}")
    if len(priorities) > 3:
        lines.append(f"另有 {len(priorities) - 3} 项优先事项。")
    lines.append(f"\n📅 今日课程 · 共 {data['courseTotal']} 节")
    lines.extend(_courses(data, 0)[1:])
    if data["unreadByTask"]["messages"]:
        lines.append("🔔 有未读任务消息。")
    if not data["complete"]:
        lines.append("还有未读取的记录，以上仅为部分结果。")
    return lines


def _tasks(data):
    key = data["section"]
    count = data["counts"][key] if "counts" in data else data["total"]
    lines = [f"📋 {SECTIONS[key]} · 共 {count} 项"]
    if count and not data["tasks"]:
        lines.append("本页没有记录，请核对查询范围。")
    for row in data["tasks"]:
        flags = []
        if row.get("late"):
            flags.append("已逾期")
        if row.get("returned") or row.get("status") == "returned":
            flags.append("已退回")
        title = _text(row["title"]) or "标题待核对"
        deadline = _deadline(row["deadline"]) if "deadline" in row else "未返回截止时间"
        lines.append("- " + " · ".join([title, deadline, *flags]))
    return lines


def _meetings(data):
    lines = [f"🗓️ {data['memberCount']} 人共同无课的时段（含本人）"]
    for row in data["slots"]:
        lines.append(f"- {row['day']} {row['start']}–{row['end']} · 净空闲 {row['netMinutes']} 分钟"
                     f"（跨度 {row['elapsedMinutes']} 分钟）")
    if not data["slots"]:
        lines.append("已查范围内没有符合条件的时段。")
    if not data["complete"]:
        lines.append("部分日期超出当前学期，无法判断是否有空。")
    if data.get("more"):
        lines.append("还有其他候选时段。")
    lines.append("仅依据课表，尚未核对其他安排或发送邀请。")
    return lines


def readable(name, output, args):
    """Project only known fields. Never replace a receipt, attachment or error."""
    data = output["result"] if "source" in output and "result" in output else output
    if not isinstance(data, dict):
        return None
    if name in ("prepare_create_task", "get_operation_preview", "decide_operation_in_chat",
                "wait_operation_result", "get_operation_status") and data.get("operationId") and output.get("remoteChat"):
        # Some clients expose only text to the model. Preserve the reference, never a proof.
        return (data.get("chatConfirmation") or data["notice"]) + "\n\n操作编号 " + data["operationId"]
    if data.get("state") == "needs_input" and data.get("notice"):
        lines = ["💬 " + _text(data["notice"])]
        for i, row in enumerate(data.get("candidates", []), 1):
            groups = "、".join(_text(g) for g in (row.get("groups") or []))
            lines.append(f"{i}. {_text(row['name'])}" + (f"（{groups}）" if groups else ""))
    elif name in ("get_today_courses", "get_my_schedule"):
        lines = _courses(data, args.get("offset", 0))
    elif name == "get_week_schedule":
        lines = _week(data)
    elif name == "get_daily_briefing" and not args.get("task_ids"):
        lines = _briefing(data)
    elif name in ("get_my_task_summary", "list_tasks"):
        lines = _tasks(data)
    elif name == "get_my_dashboard":
        lines = [f"📅 {data['day']} · 课程 {data['courses']} 节",
                 f"待交 {data['todo']} 项 · 24 小时内到期 {data['due']} 项 · 待验收 {data['review']} 项"]
    elif name == "find_meeting_slots":
        lines = _meetings(data)
    else:
        return None
    if data.get("nextOffset") is not None:
        lines.append("还有下一页，当前仅显示部分结果。")
    body = "\n".join(lines)
    if output.get("source") == "模拟数据":
        return "🧪 模拟数据 · 北京时间\n\n" + body
    return body + "\n\nHenuBCI · 北京时间"


class ConversationServer(FastMCP):
    async def call_tool(self, name, arguments):
        result = await super().call_tool(name, arguments)
        if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
            try:
                text = readable(name, result[1], arguments or {})
            except (KeyError, IndexError, TypeError, ValueError, AttributeError):
                # A partial result must not become a claim that the user has no work.
                text = "⚠️ 返回的信息不完整，暂时无法核对结果。"
            if text:
                return [TextContent(type="text", text=text)], result[1]
        return result
