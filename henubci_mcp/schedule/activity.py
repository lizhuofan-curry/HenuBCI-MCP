"""Build personal evidence from authorized reads. No disk history or inferred approvals."""
from datetime import timedelta
from time import monotonic
from henubci_mcp.attachments.local_files import Problem
from henubci_mcp.tasks.workflows import now, select, stamp


STATUS = {"active": "进行中", "completed": "已完成", "paused": "暂停"}
REVIEW = {"approved": "通过", "returned": "退回", "pending": "待验收"}


def record(row, me):
    if row["studentId"] != me or row["status"] not in STATUS:
        raise Problem("工作记录身份或状态异常。")
    data = select(row, "id title status revision")
    for k in ("createdAt", "updatedAt", "completedAt"):
        data[k] = stamp(row[k]).isoformat() if row.get(k) else None
    if not data["createdAt"] or not data["updatedAt"]:
        raise Problem("工作记录时间不完整。")
    return data


def detail(q, work_id):
    row = q._read(f"my/work/{work_id}")
    if row["id"] != work_id:
        raise Problem("工作编号不一致。")
    item = record(row, q.me)
    seen = q.work_seen
    if work_id not in seen and len(seen) >= 50:
        del seen[next(iter(seen))]
    history = seen.setdefault(work_id, [])
    if history and history[-1]["revision"] > item["revision"]:
        raise Problem("工作版本较上次回退，请刷新。")
    if not history or history[-1]["revision"] != item["revision"]:
        history.append(dict(select(item, "revision status updatedAt"), observedAt=now().isoformat()))
        del history[:-20]
    return dict(record=dict(item, description=row["description"]), observations=list(history),
                scope="正文仅当前版本。只列本次登录实际查询过的修订号、状态和时间，最多 20 次。缺失版本不可还原。")


def work_history(q, start, end, cursor):
    if start > end or (end - start).days > 92:
        raise Problem("工作历史起止日期顺序错误或超过 93 天。")
    page = q._read(f"students/{q.me}/work", scope="all", **({"cursor": cursor} if cursor else {}))
    nxt = page.get("nextCursor")
    if nxt and (nxt == cursor or not page["records"]):
        raise Problem("工作历史分页异常。")
    items = []
    for row in page["records"]:
        item = record(row, q.me)
        events = [dict(kind=k, at=item[k]) for k in ("createdAt", "updatedAt", "completedAt")
                  if item[k] and start <= stamp(item[k]).date() <= end]
        if events:
            items.append(dict(item, events=sorted(events, key=lambda e: e["at"])))
    return dict(records=items, start=str(start), end=str(end), nextCursor=nxt,
                complete=not cursor and not nxt,
                scope="北京时间。以当前记录的创建、最后更新、完成时间筛选，状态为当前值。返回空页仍须检查 nextCursor。")


def submission_events(q, tid, start, end, until, *, team=False):
    events = []
    cursor = None
    seen = set()
    for _ in range(4):
        if monotonic() >= until:
            raise Problem("报告查询时间过长，请缩小任务范围后重试。")
        data = q._snapshot(tid, None, cursor)
        if cursor is None:
            round_id = data["round"]["id"]
        elif round_id != data["round"]["id"]:
            raise Problem("任务轮次变化，请重试。")
        for s in data["submissions"]:
            ident = s["id"]
            if ident in seen or (cursor and ident >= cursor):
                raise Problem("成果分页重复。")
            seen.add(ident)
            if not team and not s["mine"]:
                continue
            ref = dict(taskId=tid, **select(s, "id roundId roundNumber version"))
            if start <= stamp(s["createdAt"]).date() <= end:
                events.append(dict(ref, kind="submission", at=s["createdAt"],
                                   excerpt=(s.get("body") or "")[:180]))
            if s.get("reviewedAt") and start <= stamp(s["reviewedAt"]).date() <= end:
                events.append(dict(ref, kind="review", at=s["reviewedAt"],
                                   status=s["status"], feedback=(s.get("feedback") or "")[:180]))
        cursor = data["nextBefore"]
        if not cursor:
            break
        if not data["submissions"] or cursor != data["submissions"][-1]["id"]:
            raise Problem("成果分页中断。")
    if team:
        for event in events:
            event.pop("feedback", None)
            event.pop("excerpt", None)
    return events, cursor


def line(value):
    return " ".join(str(value).split())[:180]


def weekly(q, day, task_ids):
    day = day or now().date()
    start = day - timedelta(days=day.weekday())
    end = start + timedelta(days=6)
    return period_report(q, start, end, task_ids, "工作周报")


def period_report(q, start, end, task_ids, heading):
    until = monotonic() + 40
    works, events, remaining = [], [], []
    cursor = None
    seen = set()
    for _ in range(4):
        if monotonic() >= until:
            raise Problem("工作记录查询时间过长，请稍后重试。")
        page = work_history(q, start, end, cursor)
        for item in page["records"]:
            if item["id"] in seen:
                raise Problem("工作记录重复，请刷新。")
            seen.add(item["id"])
            works.append(item)
        cursor = page["nextCursor"]
        if not cursor:
            break
    if cursor:
        remaining.append(dict(tool="get_work_history", start=str(start), end=str(end), cursor=cursor))
    ids = list(dict.fromkeys(task_ids or []))
    for tid in ids:
        rows, before = submission_events(q, tid, start, end, until)
        events.extend(rows)
        if before:
            remaining.append(dict(tool="get_task_full_context", task_id=tid, before=before))
    events.sort(key=lambda e: e["at"])
    submitted = [e for e in events if e["kind"] == "submission"]
    reviews = [e for e in events if e["kind"] == "review"]
    completed = sum(any(e["kind"] == "completedAt" for e in w["events"]) for w in works)
    counts = dict(records=len(works), completedWork=completed, submissions=len(submitted), reviews=len(reviews),
                  approved=sum(r["status"] == "approved" for r in reviews),
                  returned=sum(r["status"] == "returned" for r in reviews))
    draft = [f"{heading}草稿 · {start} 至 {end}（北京时间）",
             "任务范围：" + ("、".join(f"#{t}" for t in ids) or "未指定，未统计成果和验收")]
    if remaining:
        draft.append("部分数据未读完，仅汇总下列已核验记录。")
    draft.append(f"工作记录 {len(works)} 项 · 其中期间完成 {completed} 项")
    for w in works:
        kinds = {"createdAt": "创建", "updatedAt": "最后更新", "completedAt": "完成"}
        actions = "、".join(kinds[e["kind"]] + e["at"][:10] for e in w["events"])
        draft.append(f"- 工作 #{w['id']} {line(w['title'])} · {actions} · 当前{STATUS[w['status']]}")
    if not works:
        draft.append("已读范围内没有匹配的工作记录。")
    if ids:
        draft.append(f"本人提交 {len(submitted)} 次，收到验收 {len(reviews)} 次"
                     f"（通过 {counts['approved']} 次，退回 {counts['returned']} 次）")
    for e in events:
        ref = f"任务 #{e['taskId']} 第{e['roundNumber']}轮 v{e['version']}（成果 #{e['id']}）"
        what = ("提交 " + line(e["excerpt"]) if e["kind"] == "submission"
                else "验收" + REVIEW.get(e["status"], "待核对") + " " + line(e["feedback"]))
        draft.append(f"- {e['at'][:10]} {ref} · {what}")
    return dict(start=str(start), end=str(end), taskIds=ids, workRecords=works, taskEvents=events,
                counts=counts, draft="\n".join(draft), complete=not remaining, remaining=remaining,
                scope="本人工作记录和指定任务中本人提交、收到的验收分别按发生时间统计。两类来源独立，不自动推断对应关系。摘录最多 180 字；仅草稿，未发布。")
