"""Member-only views built from the existing read-only service."""

from datetime import datetime, timedelta
import hashlib
import json
import os
import tempfile
from zoneinfo import ZoneInfo

from henubci_mcp.attachments.local_files import Problem

ZONE = ZoneInfo("Asia/Shanghai")


def now():
    return datetime.now(ZONE)


def stamp(s):
    d = datetime.fromisoformat(s)
    if d.tzinfo is None:
        raise Problem("时间缺少时区，无法判断截止日。")
    return d.astimezone(ZONE)


def select(obj, keys):
    return {k: obj[k] for k in keys.split() if k in obj}


def notifications(q, task_id, category, unread, before, grouped):
    args = dict(category=category, unread=unread, grouped=grouped, keyword="")
    if task_id:
        args["taskId"] = task_id
    if before:
        args["before"] = before
    data = q._read("notifications/search", args)
    rows = []
    for item in data["messages"]:
        if task_id and item.get("taskId") != task_id:
            raise Problem("消息与任务不一致。")
        row = select(item, "id taskId title createdAt publisher")
        if grouped:
            row.update(select(item, "total unread"))
        else:
            row.update(select(item, "readAt roundId category"))
            row.update(message=item["message"][:500], truncated=len(item["message"]) > 500)
        if row.get("createdAt"):
            row["createdAt"] = stamp(row["createdAt"]).isoformat()
        rows.append(row)
    return dict(
        messages=rows,
        grouped=grouped,
        nextBefore=data.get("nextCursor"),
        scope="仅本人消息，查询不会标记已读。",
    )


def deadlines(q, days, offset):
    start = now()
    end = start + timedelta(days=days)
    page = q.list_tasks("todo", offset)
    groups = dict(overdue=[], within24h=[], upcoming=[], noDeadline=[])
    outside = 0
    for item in page["tasks"]:
        if not item.get("deadline"):
            groups["noDeadline"].append(item)
            continue
        when = stamp(item["deadline"])
        item["deadline"] = when.isoformat()
        if when > end:
            outside += 1
            continue
        bucket = (
            "overdue"
            if when <= start
            else "within24h"
            if when <= start + timedelta(days=1)
            else "upcoming"
        )
        groups[bucket].append(item)
    for key in ("overdue", "within24h", "upcoming"):
        groups[key].sort(key=lambda item: item["deadline"])
    return dict(
        groups,
        asOf=start.isoformat(),
        until=end.isoformat(),
        outsideWindow=outside,
        totalTodo=page["total"],
        nextOffset=page["nextOffset"],
        scope="本人当前轮待交，每页20条，续查保留 days 并传 offset。",
    )


def briefing(q):
    courses = q._read("my/workbench", section="courses", offset=0)
    due = deadlines(q, 7, 0)
    review = q.list_tasks("review")
    inbox = notifications(q, None, "all", True, None, True)
    if courses["day"] != now().date().isoformat() or due["asOf"][:10] != courses["day"]:
        raise Problem("已跨日或站点日期不一致，请刷新简报。")
    lessons = [select(c, "title location start finish start_period end_period") for c in courses["rows"]]
    reminders = []
    for key in ("overdue", "within24h"):
        reminders.extend(dict(taskId=t["id"], title=t["title"], action=key) for t in due[key])
    reminders.extend(
        dict(taskId=t["id"], title=t["title"], action="review", submissionId=t.get("submission_id"))
        for t in review["tasks"]
    )
    return dict(
        day=courses["day"],
        timezone="Asia/Shanghai",
        courses=lessons,
        courseTotal=courses["courses"],
        deadlines=due,
        reviews=review,
        unreadByTask=inbox,
        priorities=reminders,
        complete=not (
            due["nextOffset"]
            or review["nextOffset"]
            or inbox["nextBefore"]
            or len(lessons) < courses["courses"]
        ),
        scope="优先列出逾期、24 小时内待交和待验收。各栏独立查询，按游标续查。无排课不代表空闲。",
    )


def timeline(ctx):
    events = []

    def event(when, kind, **data):
        if when:
            events.append(dict(at=when, event=kind, **data))

    for r in ctx["rounds"]:
        ref = dict(roundId=r["id"], roundNumber=r["number"], title=r["title"])
        event(r.get("createdAt"), "published" if r["number"] == 1 else "reopened", **ref)
        event(r.get("endedAt"), "roundEnded", outcome=r.get("outcome"), **ref)
    for s in ctx["submissions"]:
        ref = dict(submissionId=s["id"], **select(s, "roundId roundNumber version authorName"))
        event(s.get("createdAt"), "submitted", **ref)
        event(s.get("reviewedAt"), "reviewed", **ref, **select(s, "reviewer feedback status"))
    events.sort(key=lambda e: (stamp(e["at"]), e["roundNumber"], e.get("submissionId", 0)))
    return dict(
        taskId=ctx["task"]["id"],
        events=events,
        nextBefore=ctx["nextBefore"],
        historyComplete=ctx["historyComplete"],
        scope="按北京时间排序。仅有时间记录的事件；续查时轮次事件会重复。",
    )


def progress(ctx):
    r = ctx["round"]
    submissions = [s for s in ctx["submissions"] if s["roundId"] == r["id"]]
    counts = {}
    for s in submissions:
        counts[s["status"]] = counts.get(s["status"], 0) + 1
    return dict(
        taskId=ctx["task"]["id"],
        round=select(r, "id number title deadline delivery outcome"),
        executors=ctx["executors"],
        formerExecutors=ctx["formerExecutors"],
        activeCount=len(ctx["executors"]),
        versionsByStatus=counts,
        submissions=[
            select(s, "id authorName version createdAt status reviewedAt reviewer feedback")
            for s in submissions
        ],
        nextBefore=ctx["nextBefore"],
        historyComplete=ctx["historyComplete"],
        scope="按所选轮次已读取的提交版本统计。共享成果、同名成员和重提不能换算成人员完成率。未见提交不代表未工作。",
    )


def digest(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def snapshot(ctx):
    r = ctx["round"]
    # No participant names, task bodies, messages, filenames or URLs on disk.
    fields = {
        k: digest(r.get(k))
        for k in ("title", "description", "myAssignment", "deadline", "delivery", "kind")
    }
    fields["status"] = digest(ctx["task"]["status"])
    fields["roster"] = digest(sorted(digest(m) for m in ctx["executors"] + ctx["formerExecutors"]))
    fields["rounds"] = digest(ctx["rounds"])
    fields["requirements"] = digest(r["attachments"])
    versions = {
        str(s["id"]): dict(
            content=digest(select(s, "body links attachments")),
            review=digest(select(s, "status feedback reviewer reviewedAt")),
        )
        for s in ctx["submissions"]
    }
    return dict(at=now().isoformat(), roundId=r["id"], fields=fields, versions=versions)


def baseline_folder(files, create=False):
    if not files:
        raise Problem("请先配置本机个人目录。")
    for path in (files.root, files.root / "changes", files.root / "changes" / files.account):
        if create:
            path.mkdir(mode=0o700, exist_ok=True)
        if path.is_symlink() or (path.exists() and (not path.is_dir() or path.stat().st_mode & 0o077)):
            raise Problem("任务快照目录必须仅限本人访问。")
    return path


def changes(q, task_id, advance):
    # Only compare full, consistent cross-round submission histories.
    ctx = q.get_task_full_context(task_id, max_pages=8)
    if not ctx["historyComplete"]:
        raise Problem("历史超过单次读取上限，无法可靠比较。本地基线保持不变。")
    current = snapshot(ctx)
    folder = baseline_folder(q.files, advance)
    path = folder / f"{task_id}.json"
    if path.is_symlink():
        raise Problem("快照路径异常。")
    old = None
    if path.exists():
        try:
            if path.stat().st_size > 131072:
                raise ValueError
            old = json.loads(path.read_text())
            if not isinstance(old, dict) or set(old) != set(current):
                raise ValueError
        except (ValueError, UnicodeError):
            raise Problem("快照损坏，请在控制中心确认后重建。")
    out = dict(
        taskId=task_id,
        firstCheck=old is None,
        asOf=current["at"],
        saved=advance,
        changedFields=[],
        newSubmissions=[],
        updatedSubmissions=[],
        reviewChanges=[],
        missingIds=[],
        scope="与上次保存的检查比较当前轮要求、名单、轮次索引及跨轮成果。首次检查无历史可比较。saved 表示是否保存本次基线。",
    )
    if old:
        out.update(since=old["at"], roundChanged=old["roundId"] != current["roundId"])
        out["changedFields"] = [k for k, v in current["fields"].items() if old["fields"].get(k) != v]
        index = old["versions"]
        for s in ctx["submissions"]:
            ident = str(s["id"])
            item = select(s, "id roundNumber version status reviewedAt")
            if ident not in index:
                out["newSubmissions"].append(item)
            else:
                if index[ident]["content"] != current["versions"][ident]["content"]:
                    out["updatedSubmissions"].append(item)
                if index[ident]["review"] != current["versions"][ident]["review"]:
                    out["reviewChanges"].append(dict(item, feedback=s.get("feedback")))
        out["missingIds"] = sorted(int(i) for i in index.keys() - current["versions"].keys())
    out["current"] = dict(
        select(ctx["round"], "id number title deadline"),
        status=ctx["task"]["status"],
        executorCount=len(ctx["executors"]),
        attachmentCount=len(ctx["round"]["attachments"]),
    )
    if advance:
        with tempfile.NamedTemporaryFile("w", dir=folder, delete=False) as tmp:
            json.dump(current, tmp)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, path)
    return out
