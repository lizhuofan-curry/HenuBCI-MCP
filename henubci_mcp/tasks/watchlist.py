"""Per-account watch state. All business reads go through existing Queries methods."""

import json
from datetime import timedelta
import os
from pathlib import Path
import tempfile
import time
import httpx
from henubci_mcp.attachments.local_files import Problem
from henubci_mcp.tasks import workflows

MAX_TASKS = 30
PAGE = 3
HISTORY = 50


def folder(q, create=False):
    if not q.files:
        raise Problem("需要本人本机存储目录。")
    root = q.files.root
    for path in (root, root / "watch", root / "watch" / q.files.account):
        if path.is_symlink():
            raise Problem("关注目录不能使用符号链接。")
        if create:
            path.mkdir(exist_ok=True, mode=0o700)
        if path.exists() and (not path.is_dir() or path.stat().st_mode & 0o077):
            raise Problem("请将关注目录权限设为仅本人可读写。")
    return path


def ids(q):
    return sorted(int(p.stem) for p in folder(q).glob("*.json") if p.stem.isdecimal())


def load(q, tid):
    path = folder(q) / f"{tid}.json"
    if path.is_symlink():
        raise Problem("关注记录路径异常。")
    if not path.exists():
        return None
    try:
        if path.stat().st_size > 524288 or path.stat().st_mode & 0o077 or not path.is_file():
            raise ValueError
        state = json.loads(path.read_bytes())
        if state["task"] != tid or not isinstance(state["events"], list) or not state["base"]["at"]:
            raise ValueError
        return state
    except (KeyError, TypeError, ValueError):
        raise Problem("关注记录无法读取，已保留原文件。")


def save(q, state):
    d = folder(q, True)
    path = d / f"{state['task']}.json"
    with tempfile.NamedTemporaryFile("w", dir=d, delete=False) as f:
        temp = Path(f.name)
        try:
            json.dump(state, f)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def snapshot(q, tid):
    ctx = q.get_task_full_context(tid, max_pages=8)
    if not ctx["historyComplete"]:
        raise Problem("任务历史未读全，未更新关注基线。")
    current = workflows.snapshot(ctx)
    current["fileKeys"] = sorted(file_map(ctx))
    return current, ctx


def file_map(ctx):
    # Identify additions without storing a filename, URL, text or raw file ID.
    out = {}
    for row in [ctx["round"], *ctx["submissions"]]:
        for f in row["attachments"]:
            key = workflows.digest(f["id"])
            out[key] = dict(
                name=f.get("name", "附件暂不可用"), source="submission" if "version" in row else "task"
            )
    return out


def progress(ctx, now):
    monday = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)

    def during(value):
        return bool(value) and monday <= workflows.stamp(value) <= now

    done = any(r.get("outcome") == "completed" and during(r.get("endedAt")) for r in ctx["rounds"])
    submitted = [s for s in ctx["submissions"] if during(s.get("createdAt"))]
    return dict(
        completed=done, submissions=len(submitted), mine=sum(bool(s.get("mine")) for s in submitted)
    )


def report_rows(d):
    focus = [f"#{x['taskId']}  {x['text']}" for x in d["suggestions"]]
    files = [
        f"#{x['taskId']}  {x['name']} · " + ("任务要求" if x["source"] == "task" else "成果")
        for x in d["newAttachments"]
    ]
    w = d["weekly"]
    if not w["taskIds"]:
        files = ["暂无可统计的关注任务"]
        totals = ["暂无可统计的关注任务"]
    else:
        if not files:
            files = [
                "本批未发现新增附件" if d["attachmentComparisonComplete"] else "缺少完整对照，暂无法判断"
            ]
        if d["moreAttachments"]:
            files.append("更多附件请打开对应任务查看")
        totals = [
            f"本周完成过的任务 {w['completedTasks']} 项  ·  新增提交 {w['submissions']} 次  ·  其中本人 {w['mine']} 次"
        ]
    return [
        ("今日重点 · 本机规则建议", focus or ["暂无优先事项"]),
        ("最近新增附件 · 与关注基线对比", files),
        ("本周工作进度 · 本批关注任务", totals + [w["scope"]]),
    ]


def watch(q, tid):
    state = load(q, tid)
    if not state and len(ids(q)) >= MAX_TASKS:
        raise Problem("已达 30 项关注上限。")
    current, ctx = snapshot(q, tid)
    title = ctx["round"]["title"]
    if not state:
        save(q, dict(task=tid, base=current, events=[]))
    return dict(
        taskId=tid, title=title, added=not state, since=(state or {"base": current})["base"]["at"]
    )


def remove(q, tid):
    q.get_my_dashboard()
    path = folder(q) / f"{tid}.json"
    if path.is_symlink():
        raise Problem("关注记录路径异常。")
    existed = path.exists()
    path.unlink(missing_ok=True)
    return dict(taskId=tid, removed=existed)


def listing(q):
    q.get_my_dashboard()
    return dict(taskIds=ids(q), limit=MAX_TASKS, scope="仅列出本人保存在本机的编号。")


def delta(old, new):
    before, after = old["versions"], new["versions"]
    changes = [k for k, v in new["fields"].items() if old["fields"].get(k) != v]
    if old["roundId"] != new["roundId"]:
        changes.append("round")
    for field, label in (("content", "submission"), ("review", "review")):
        if any(before[k][field] != after[k][field] for k in before.keys() & after.keys()):
            changes.append(label)
    if after.keys() - before.keys():
        changes.append("newSubmission")
    if before.keys() - after.keys():
        changes.append("missingSubmission")
    return changes


def check(q, offset=0, advance=False):
    watched = listing(q)["taskIds"]
    items = []
    start = time.monotonic()
    for tid in watched[offset : offset + PAGE]:
        if items and time.monotonic() - start > 15:
            break
        try:
            state = load(q, tid)
            snap, ctx = snapshot(q, tid)
            title = ctx["round"]["title"]
            previous = state["base"]
            changes = delta(previous, snap)
            files = file_map(ctx)
            added = [
                v for k, v in files.items() if "fileKeys" in previous and k not in previous["fileKeys"]
            ]
            weekly = progress(ctx, workflows.stamp(snap["at"]))
            if advance:
                if changes:
                    state["events"] = [
                        dict(at=snap["at"], since=previous["at"], fields=changes),
                        *state["events"],
                    ][:HISTORY]
                state["base"] = snap
                save(q, state)
            items.append(
                dict(
                    taskId=tid,
                    title=title,
                    since=previous["at"],
                    checkedAt=snap["at"],
                    fields=changes,
                    weekly=weekly,
                    fileBaselineKnown="fileKeys" in previous,
                    newAttachments=added[:15],
                    newAttachmentCount=len(added),
                    saved=advance,
                    events=len(state["events"]),
                )
            )
        except (Problem, httpx.HTTPError, KeyError, ValueError, TypeError, OSError) as exc:
            if getattr(exc, "state", "") == "expired":
                raise
            items.append(dict(taskId=tid, saved=False, issue="未能完整核验，保留上次检查记录。"))
    end = offset + len(items)
    return dict(
        items=items,
        total=len(watched),
        nextOffset=end if end < len(watched) else None,
        complete=end >= len(watched) and not any("issue" in t for t in items),
    )


def history(q, tid):
    q._snapshot(tid, None, None)
    state = load(q, tid)
    return dict(
        taskId=tid,
        watched=bool(state),
        events=state["events"] if state else [],
        scope="最多保留最近 50 次有变化的检查，无法还原检查间的全部操作。",
    )


def briefing(q, offset):
    out = workflows.briefing(q)
    out["watch"] = check(q, offset)
    items = out["watch"]["items"]
    checked = [i for i in items if "issue" not in i]
    if any(i["checkedAt"][:10] != out["day"] for i in checked):
        raise Problem("跨日检查，请刷新简报。")
    week = workflows.stamp(out["deadlines"]["asOf"])
    out["weekly"] = dict(
        taskIds=[i["taskId"] for i in checked],
        start=str(week.date() - timedelta(days=week.weekday())),
        through=out["day"],
        completedTasks=sum(i["weekly"]["completed"] for i in checked),
        submissions=sum(i["weekly"]["submissions"] for i in checked),
        mine=sum(i["weekly"]["mine"] for i in checked),
        scope=f"北京时间周一至今 · 可核验 {len(checked)} / 共关注 {out['watch']['total']} 项 · 完成按任务去重，提交按版本计",
    )
    out["newAttachments"] = [
        dict(f, taskId=i["taskId"], since=i["since"]) for i in checked for f in i["newAttachments"]
    ]
    out["moreAttachments"] = any(i["newAttachmentCount"] > len(i["newAttachments"]) for i in checked)
    out["attachmentComparisonComplete"] = len(checked) == len(items) and all(
        i["fileBaselineKnown"] for i in checked
    )
    suggestions = {}

    def suggest(tid, text):
        suggestions.setdefault(tid, dict(taskId=tid, text=text))

    for t in out["priorities"]:
        suggest(
            t["taskId"],
            {
                "overdue": "处理逾期任务",
                "within24h": "核对临近截止的交付要求",
                "review": "查看待验收成果",
            }[t["action"]],
        )
    for i in checked:
        if i["fields"]:
            suggest(i["taskId"], "核对本次发现的变化")
    for k in ("upcoming", "noDeadline"):
        for t in out["deadlines"][k]:
            suggest(
                t["id"], "查看本轮要求并安排提交" if k == "upcoming" else "核对任务要求并确认交付时间"
            )
    out["suggestions"] = list(suggestions.values())[:5]
    out["sources"] = dict(
        workbench="网站当前工作台",
        weekly="关注任务的轮次和提交时间",
        newAttachments="当前轮要求与跨轮成果附件对比本机关注基线",
        suggestions="本机规则建议，非网站指令或 AI 生成",
    )
    out["complete"] = (
        out["complete"]
        and out["watch"]["complete"]
        and out["attachmentComparisonComplete"]
        and not out["moreAttachments"]
    )
    return out


FIELDS = dict(
    title="标题",
    description="任务正文",
    roster="人员",
    rounds="轮次信息",
    requirements="任务附件",
    status="状态",
    deadline="截止时间",
    myAssignment="分工",
    delivery="交付要求",
    kind="类型",
    round="重新开启",
    submission="成果修改",
    newSubmission="新增成果",
    missingSubmission="成果列表减少",
    review="验收意见",
)


def names(item):
    return "、".join(FIELDS.get(f, f) for f in item.get("fields", []))
