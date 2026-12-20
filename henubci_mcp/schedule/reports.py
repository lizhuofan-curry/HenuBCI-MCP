"""Plain text views for the optional desktop client."""
from henubci_mcp.schedule.activity import STATUS


def render(tool, data):
    lines = []
    if tool == "get_week_schedule":
        lines.append(f"第 {data['week']} 周 · 共 {data['courseCount']} 节课程")
        for d in data["days"]:
            lines.append(f"{d['day']}  周{'一二三四五六日'[d['weekday']-1]}")
            for c in d["courses"]:
                lines.append(f"  {c['start']}–{c['end']}  {c['name']}  {c.get('location') or ''}")
            if not d["courses"]:
                lines.append("  无排课")
    elif tool == "get_task_calendar":
        lines.append(f"{data['start']} 至 {data['end']}")
        for item in data["events"] + data["undated"]:
            deadline = (item.get("deadline") or "未设截止日期")[:16].replace("T", " ")
            lines.append(f"{deadline}  #{item['id']}  {item['title']}")
        if len(lines) == 1:
            lines.append("本页没有匹配事项。")
    elif tool in ("find_meeting_slots", "plan_task_slots"):
        for s in data.get("slots", data.get("proposals", [])):
            title = f"  #{s['taskId']} {s['title']}" if "taskId" in s else ""
            lines.append(f"{s['day']}   {s['start']}–{s['end']}{title}")
        if not lines:
            lines.append("没有可推荐时段。")
        for s in data.get("unscheduled", []):
            lines.append(f"#{s['taskId']}  {s['reason']}")
        if data["outsideSemester"]:
            lines.append("学期外未核验：" + "、".join(data["outsideSemester"]))
    elif tool == "get_work_record_detail":
        r = data["record"]
        lines.extend([f"#{r['id']}  {r['title']} · {STATUS[r['status']]}", r["description"], "本次会话观察"])
        for e in data["observations"]:
            lines.append(f"修订 {e['revision']} · {STATUS[e['status']]} · {e['updatedAt']}")
    elif tool == "get_work_history":
        for r in data["records"]:
            lines.append(f"#{r['id']}  {r['title']} · 当前{STATUS[r['status']]}")
            for e in r["events"]:
                name = {"createdAt": "创建", "updatedAt": "最后更新", "completedAt": "完成"}[e["kind"]]
                lines.append(f"  {name}  {e['at']}")
        if not lines:
            lines.append("本页没有匹配记录。")
    else:
        lines.append(data["draft"])
        if data["remaining"]:
            lines.append("未读完，请用 MCP 的 remaining 参数继续查询。")
    if data.get("scope"):
        lines.extend(["", data["scope"]])
    return "\n".join(lines)
