"""Plain text for a pending operation. Never infer a decision from display text."""

from datetime import datetime, timedelta, timezone
import re
from collections import Counter

LABELS = {
    "scheduleImport": "覆盖本人当学期课表并生成历史版本",
    "group": "管理小组",
    "replaceTask": "综合编辑任务",
    "cleanup": "永久删除本人未关联附件",
    "workCreate": "新增工作记录",
    "workUpdate": "修改工作记录",
    "workDelete": "删除工作记录",
    "courseCreate": "新增课程",
    "courseUpdate": "修改课程",
    "courseDelete": "删除课程",
    "notificationsRead": "标记消息已读",
    "notificationsDelete": "删除已读消息",
    "workflow": "确认整组操作（全部成功才生效）",
    "claim": "领取公告",
    "close": "停止领取",
    "edit": "修改任务",
    "capacity": "修改人数上限",
    "delivery": "切换交付方式",
    "deadline": "调整截止时间",
    "cancel": "撤销任务",
    "create": "布置任务",
    "assign": "替换名单",
    "submit": "提交成果",
    "review": "验收或退回",
    "complete": "手动完成",
    "reopen": "重新开启",
    "upload": "上传未关联附件",
}


def _text(value, limit=120):
    if not isinstance(value, str):
        return ""
    line = " ".join(value.split())
    line = "".join(c for c in line if c.isprintable())
    line = line[:limit] + ("…" if len(line) > limit else "")
    return re.sub(r"([\\`*_[\]<>|~])", r"\\\1", line)


def _time(value):
    if not isinstance(value, str):
        return ""
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo:
            return dt.astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S 北京时间")
    except ValueError:
        pass
    return _text(value, 48)


def _details(preview, *, direct=False):
    # Edited fields and replacement rosters are under "after". For an
    # assignment, top-level members are the old roster.
    target = next((preview[k] for k in ("task", "after", "record", "course")
                   if isinstance(preview.get(k), dict)), preview)
    title = _text(target.get("title") or target.get("name") or preview.get("title"))
    announcement = target.get("kind") == "announcement"
    if title:
        yield "📌 " + ("公告" if announcement else "") + f"「{title}」"
    description = _text(target.get("description") or preview.get("body") or preview.get("reason"), 20000 if direct else 180)
    if description:
        yield "📄 " + description
    if "deadline" in target:
        deadline = target["deadline"]
        yield "📅 截止时间 " + ("未设置" if deadline is None else _time(deadline) or "待核对")
    decision = {"approve": "通过", "return": "退回"}.get(preview.get("decision"))
    if decision:
        yield "🔎 拟" + decision
    labels = {}
    members = target.get("members", preview.get("members"))
    if isinstance(members, list):
        selected = members if direct else members[:5]
        counts = Counter(_text(m.get("name")) for m in selected if isinstance(m, dict))
        names = []
        for m in selected:
            if not isinstance(m, dict):
                continue
            name = _text(m.get("name"), 120 if direct else 30)
            if direct and "id" in m:
                if not name or counts[name] > 1:
                    name += f"（#{m['id']}）"
                labels[m["id"]] = name
            names.append(name)
        shown = "、".join(filter(None, names))
        if direct and announcement:
            yield "👥 " + ("预先加入 " + shown if shown else "未预先指定成员")
        else:
            yield f"👥 涉及 {len(members)} 人" + (" · " + shown if shown else "") + ("等" if not direct and len(members) > 5 and shown else "")
    if direct:
        groups = preview.get("groups")
        if groups:
            yield "小组 " + "、".join(_text(name) for name in groups.values())
        if target.get("delivery") in ("individual", "shared"):
            yield "📦 " + ("共同提交" if target["delivery"] == "shared" else "个人提交")
        if announcement:
            limit = target.get("capacity")
            quota = f"总人数上限 {limit} 人" if limit is not None else "不限人数"
            if limit is not None and isinstance(members, list) and len(members) >= limit:
                yield f"📣 预先加入者已占满名额 · {quota}"
            else:
                yield f"📣 开放领取 · {quota}"
        elif target.get("capacity") is not None:
            yield f"人数上限 {target['capacity']}"
        for item in target.get("personalAssignments") or []:
            member = labels.get(item["studentId"], f"#{item['studentId']}")
            yield f"分工 {member} · " + _text(item["description"], 20000)
        for item in preview.get("files") or []:
            yield "📎 " + _text(item["name"], 512) + f"（{item['size']} 字节）"
    counts = []
    for field, label in (("files", "附件"), ("added", "新增成员"), ("removed", "移除成员"),
                         ("notifications", "消息"), ("courses", "课程")):
        if isinstance(preview.get(field), list):
            counts.append(f"{label} {len(preview[field])}")
    if type(preview.get("notifyCount")) is int:
        counts.append(f"预计通知 {preview['notifyCount']} 人")
    if counts:
        yield "📋 " + " · ".join(counts)
    if preview.get("startsNewRound"):
        yield "⚠️ 将开启新一轮"
    if preview.get("autoComplete"):
        yield "⚠️ 将自动完成本轮"


def pending_summary(data):
    preview = data.get("preview")
    action = LABELS.get(data.get("action"), "这项操作")
    if (data.get("action") == "create" and isinstance(preview, dict)
            and isinstance(preview.get("task"), dict) and preview["task"].get("kind") == "announcement"):
        action = "发布公告"
    lines = [f"📝 待确认 · {action} · 尾号 {data['operationId'][-6:]}"]
    if isinstance(preview, dict):
        lines.extend(_details(preview, direct=bool(data.get("chatExecution"))))
        if isinstance(preview.get("steps"), list):
            for index, step in enumerate(preview["steps"], 1):
                lines.append(f"{index}. " + LABELS.get(step.get("action"), "请核对该步骤"))
                lines.extend(_details(step))
    else:
        lines.append("请按原编号查看完整预览。")
    if expiry := _time(data.get("expiresAt")):
        lines.append("⏳ 草稿到期 " + expiry)
    if data.get("chatExecution"):
        if not preview:
            return "\n".join(lines)
        lines.append("🔑 对话授权到期 " + _time(data.get("chatExpiresAt")))
        lines.append("\n请单独回复一项\n✅ 确认（立即发布）\n❌ 拒绝（作废）\n⏸️ 暂缓（保留至到期）")
        return "\n".join(lines)
    lines.append("请在确认页核对全文后选择 ✅ 确认执行或 ❌ 拒绝。⏸️ 暂不处理会保留草稿至到期。")
    return "\n".join(lines)
