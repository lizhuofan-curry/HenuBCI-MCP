"""Resolve dates and visible roster entries without guessing the recipient."""
from datetime import date, datetime, timedelta
import re
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import BeforeValidator, Field

from henubci_mcp.attachments.local_files import Problem

SH = ZoneInfo("Asia/Shanghai")
DAY = r"(?:今天|明天|后天|昨天|(?:上|本|这|下|下下)?(?:周|星期|礼拜)[一二三四五六日天]|[0-9]{4}-[0-9]{2}-[0-9]{2})"
NUM = "零一二三四五六七八九十"


def parse_day(value, today=None):
    if type(value) is date:
        return value
    if not isinstance(value, str) or not re.fullmatch(DAY, value.strip()):
        raise ValueError("请使用北京时间日期 YYYY-MM-DD、明天或下周五")
    word = value.strip().replace("星期", "周").replace("礼拜", "周")
    now = today or datetime.now(SH).date()
    if "周" in word:
        delta = {"上": -1, "": 0, "本": 0, "这": 0, "下": 1, "下下": 2}[word.split("周")[0]]
        return now + timedelta(days=delta*7 + "一二三四五六日".index(word[-1].replace("天","日")) - now.weekday())
    if word.endswith("天"):
        return now + timedelta(days={"昨天":-1, "今天":0, "明天":1, "后天":2}[word])
    return date.fromisoformat(word)


SECTIONS = {"待交": "todo", "待办": "todo", "临期": "due", "待验收": "review"}
Section = Annotated[Literal["todo", "due", "review"],
                    BeforeValidator(lambda s: SECTIONS.get(s, s) if isinstance(s, str) else s,
                                    json_schema_input_type=Literal["todo", "due", "review", "待交", "待办", "临期", "待验收"])]

Day = Annotated[date, BeforeValidator(parse_day, json_schema_input_type=str)]
Names = Annotated[list[Annotated[str, Field(min_length=1, max_length=40)]], Field(min_length=1, max_length=10)]


def deadline_at(value, today=None):
    if value is None:
        return None
    word = value.strip()
    try:
        stamp = datetime.fromisoformat(word)
    except ValueError:
        stamp = None
    if stamp and stamp.tzinfo:
        return stamp.isoformat()
    word = re.sub(r"^(今|明)(早|晚)上?", lambda m: m[1] + "天" + ("上午" if m[2] == "早" else "晚上"), word)
    word = word.replace("早上", "上午").replace("夜里", "晚上")
    # Bare dates and vague periods are not an instruction to invent a cutoff.
    match = re.fullmatch(rf"({DAY})\s*(上午|中午|下午|晚上)?\s*([0-9]{{1,2}}|十[一二]?|[一二两三四五六七八九])"
                         r"(?:(?:点|时)(整|半|一刻|三刻|[0-9]{1,2}分?|(?:[二三四五]?十[一二三四五六七八九]?|零?[一二三四五六七八九])分)?|[:：]([0-9]{2}))前?", word)
    if not match:
        raise ValueError("请补充准确截止时刻，例如下周五晚上八点，或带时区的 ISO 时间")
    day, period, h, m, minutes = match.groups()
    h = h.replace("两", "二")
    hour = int(h) if h.isdecimal() else 10 + NUM.index(h[1]) if len(h) == 2 else NUM.index(h)
    part = (minutes or m or "0").rstrip("分")
    fractions = {"整": 0, "一刻": 15, "半": 30, "三刻": 45}
    if part in fractions:
        minute = fractions[part]
    elif part.isdecimal():
        minute = int(part)
    elif "十" in part:
        tens, ones = part.split("十")
        minute = 10 * NUM.index(tens or "一") + NUM.index(ones or "零")
    else:
        minute = NUM.index(part[-1])
    if not period and minutes is None and 1 <= hour < 12:
        raise ValueError("请指明上午、下午或用 24 小时制")
    if period:
        if not 1 <= hour <= 12 or (hour == 12 and period != "中午") or (
                period == "中午" and hour not in (11,12,1)):
            raise ValueError("请用 24 小时制明确时刻")
        if period == "晚上" and hour < 6:
            raise ValueError("请用具体日期和 24 小时制说明是凌晨还是下午")
        if period in ("下午", "晚上") or (period == "中午" and hour == 1):
            hour += 12
    return datetime.combine(parse_day(day, today), datetime.min.time(), SH).replace(
        hour=hour, minute=minute).isoformat()


DeadlineValue = Annotated[str, BeforeValidator(lambda v: deadline_at(v) if isinstance(v, str) else v)]


def candidates(q, kind, word):
    word = word.strip()
    if not word or any(c in word for c in "%_\\") or (kind == "member" and any(c.isdigit() for c in word)):
        raise Problem("请提供姓名或小组名")
    rows = q._read("students", q=word) if kind == "member" else q._read("groups")
    return [{"id": r["id"], "name": r["name"]} for r in rows
            if word.casefold() in r["name"].casefold() and type(r["id"]) is int and r["id"] > 0]


def resolve(q, kind, names):
    result = []
    for query in names or []:
        rows = candidates(q, kind, query)
        exact = [r for r in rows if r["name"] == query.strip()]
        if len(exact) != 1:
            # Never auto-select even a single substring match. Use visible affiliations
            # to distinguish duplicates. The directory has no verified class year.
            choices = (exact or rows)[:10]
            if kind == "member" and len(exact) > 1:
                groups = q._read("groups")
                for choice in choices:
                    choice["groups"] = [g["name"] for g in groups if any(
                        m["studentId"] == choice["id"] for m in g["members"])][:3]
            label = "成员" if kind == "member" else "小组"
            if not choices:
                notice = f"没有找到匹配的{label}，请核对全名。"
            elif len(exact) > 1:
                notice = f"有多位同名{label}，你指的是哪一位？" if kind == "member" else "有多个同名小组，请核对要选的小组。"
            else:
                notice = f"只找到名称相近的{label}，请核对全名后再继续。"
            return {"state":"needs_input", "field":kind, "query":query,
                    "reason":"ambiguous" if len(exact)>1 else "partial" if rows else "not_found",
                    "candidates":choices, "notice":notice}
        result.append(exact[0]["id"])
    return list(dict.fromkeys(result))


def roster(q, member_ids, group_ids, member_names, group_names, *, allow_empty=False):
    if (member_names and member_ids) or (group_names and group_ids):
        raise Problem("同类目标的姓名和编号请二选一。")
    if not allow_empty and not any((member_names, group_names, member_ids, group_ids)):
        raise Problem("请指定执行成员或小组。")
    members = resolve(q, "member", member_names) if member_names else member_ids or []
    if isinstance(members, dict):
        return members
    groups = resolve(q, "group", group_names) if group_names else group_ids or []
    if isinstance(groups, dict):
        return groups
    return members, groups


def attendees(q, ids, names, groups):
    result = roster(q, ids, None, names, groups)
    if isinstance(result, dict):
        return result
    members, group_ids = result
    if group_ids:
        current = {row["id"]:row for row in q._read("groups")}
        for key in group_ids:
            if key not in current or not current[key]["members"]:
                raise Problem("小组已变化或没有成员，请重新核对。")
            members = members + [m["studentId"] for m in current[key]["members"]]
    participants = list(dict.fromkeys(members))
    if len(participants) > 15:
        raise Problem("超过 15 名参会成员，请缩小范围。")
    return participants
