"""Beijing teaching calendar, visible deadlines and read-only time suggestions."""
from datetime import date, datetime, time, timedelta
from time import monotonic
from henubci_mcp.attachments.local_files import Problem
from henubci_mcp.tasks.workflows import ZONE, now, stamp, select


def minute(value):
    t = time.fromisoformat(value)
    if t.tzinfo or t.second or t.microsecond:
        raise Problem("课表时间精度异常。")
    return 60 * t.hour + t.minute


def clock(value):
    return f"{value // 60:02d}:{value % 60:02d}"


def term_config(q):
    cal = q._read("availability/query", {"weekday": 1, "studentIds": [q.me]})
    term = cal["semester"]
    start, end = [date.fromisoformat(term[k]) for k in ("startDate", "endDate")]
    return term, start, end, cal["periods"]


def schedule(q, week, day):
    if week is not None and day is not None:
        raise Problem("教学周和日期只能指定一个。")
    term, first, last, periods = term_config(q)
    if not week:
        day = day or now().date()
        if not first <= day <= last:
            raise Problem("日期不在当前学期。")
        week = (day - first).days // 7 + 1
    start = first + timedelta(weeks=week - 1)
    if week > term["weekCount"] or start > last:
        raise Problem("教学周超出当前学期。")
    result = q._read(f"students/{q.me}/schedule", semester=int(term["id"]), week=week)
    if result["member"]["id"] != q.me:
        raise Problem("课表身份不匹配。")
    times = {p["periodNo"]: p for p in periods}
    days = []
    for i in range(7):
        d = start + timedelta(days=i)
        if d > last:
            break
        courses = []
        for c in result["courses"]:
            if week not in c["weeks"] or c["weekday"] != d.isoweekday():
                continue
            if c["semesterId"] != term["id"]:
                raise Problem("课表学期不匹配。")
            a, b = c["startPeriod"], c["endPeriod"]
            if a > b or a not in times or b not in times:
                raise Problem("课表节次不完整。")
            courses.append(dict(select(c, "id name teacher location note color weeks startPeriod endPeriod"),
                                start=clock(minute(times[a]["startTime"])),
                                end=clock(minute(times[b]["endTime"]))))
        days.append(dict(day=str(d), weekday=d.isoweekday(),
                         courses=sorted(courses, key=lambda c: c["start"])))
    return dict(week=week, semesterId=term["id"], days=days,
                courseCount=sum(len(d["courses"]) for d in days), timezone="Asia/Shanghai")


def calendar(q, start, days, offset):
    instant = now()
    start = start or instant.date()
    stop = start + timedelta(days=days)
    page = q.list_tasks("todo", offset)
    events, undated = [], []
    for t in page["tasks"]:
        item = select(t, "id title round_id")
        if not t.get("deadline"):
            undated.append(item)
            continue
        due = stamp(t["deadline"])
        if start <= due.date() < stop:
            events.append(dict(item, deadline=due.isoformat(), overdue=due < instant))
    events.sort(key=lambda x: stamp(x["deadline"]))
    nxt = page["nextOffset"]
    if nxt is None and page["total"] > offset + len(page["tasks"]):
        raise Problem("待交任务分页中断，请刷新。")
    return dict(start=str(start), end=str(stop - timedelta(days=1)), events=events,
                undated=undated, nextOffset=nxt, totalTodo=page["total"],
                complete=offset == 0 and nxt is None,
                scope="仅本人当前待交任务，按北京时间截止日筛选。无截止日期项单列。无命中也需检查 nextOffset。")


def split_periods(r, periods):
    # The API sums teaching minutes even when an interval spans the lunch break.
    blocks = []
    a, b = r["startPeriod"], r["endPeriod"]
    if not 1 <= a <= b <= 100:
        raise Problem("空闲节次异常。")
    for n in range(a, b + 1):
        p = periods.get(n)
        if not p:
            raise Problem("空闲节次不完整。")
        left, right = minute(p["startTime"]), minute(p["endTime"])
        if left >= right or (blocks and left < blocks[-1][-1][1]):
            raise Problem("空闲节次时间冲突。")
        if blocks and left - blocks[-1][-1][1] <= 20:
            blocks[-1].append((left, right))
        else:
            blocks.append([(left, right)])
    return blocks


def free_ranges(result, row, minimum):
    periods = {p["periodNo"]: p for p in result["periods"]}
    ranges = []
    for item in row["ranges"]:
        for block in split_periods(item, periods):
            net = sum(b - a for a, b in block)
            if net >= minimum:
                a, b = block[0][0], block[-1][1]
                ranges.append(dict(startTime=clock(a), endTime=clock(b), durationMinutes=net,
                                   netMinutes=net, elapsedMinutes=b-a))
    return ranges


def windows(q, members, start, days, duration, earliest, latest, until, *, segments=None, net=False):
    """Use only returned free periods. Never join ranges across an unverified gap."""
    instant = now()
    start = start or instant.date()
    if start < instant.date():
        raise Problem("排期起日不能早于今天。")
    lo, hi = minute(earliest), minute(latest)
    if hi - lo < duration:
        raise Problem("每天的查询时段短于所需时长。")
    ids = list(dict.fromkeys([q.me, *members]))
    if members and len(ids) < 2:
        raise Problem("请至少选择一名其他成员。")
    term, first, last, _ = term_config(q)
    rows, outside = [], []
    for i in range(days):
        d = start + timedelta(days=i)
        week = (d - first).days // 7 + 1
        if not (first <= d <= last and 1 <= week <= term["weekCount"]):
            outside.append(str(d))
            continue
        if monotonic() >= until:
            raise Problem("排期查询时间过长，请减少天数后重试。")
        result = q._read("availability/query", dict(studentIds=ids, week=week,
                                                    weekday=d.isoweekday(), minimumMinutes=0))
        row = result["days"][0]
        if (result["semester"]["id"] != term["id"] or row["date"] != str(d)
                or {m["id"] for m in result["members"]} != set(ids)):
            raise Problem("空闲查询的成员、日期或学期不匹配。")
        periods = {p["periodNo"]: p for p in result["periods"]}
        floor = lo
        if d == instant.date():
            floor = max(lo, instant.hour * 60 + instant.minute + bool(instant.second or instant.microsecond))
        for r in row["ranges"]:
            for block in split_periods(r, periods):
                if net:
                    # Match the mini program: only whole upcoming periods count.
                    block = [(a, b) for a, b in block if a >= floor and b <= hi]
                    if sum(b - a for a, b in block) < duration:
                        continue
                x, y = max(floor, block[0][0]), min(hi, block[-1][1])
                if y - x >= duration:
                    rows.append((d, x, y))
                    if segments is not None:
                        segments[d, x, y] = block
    rows = sorted(set(rows))
    for prev, cur in zip(rows, rows[1:]):
        if prev[0] == cur[0] and cur[1] < prev[2]:
            raise Problem("空闲时段重叠，请重新查询。")
    return rows, outside, len(ids)


def slot(d, start, duration):
    return dict(day=str(d), start=clock(start), end=clock(start + duration), minutes=duration)


def meetings(q, members, start, days, duration, earliest, latest, limit, basis="elapsed"):
    if basis not in ("net", "elapsed"):
        raise Problem("请选择 net 或 elapsed。")
    segments = {}
    rows, outside, count = windows(q, members, start, days, duration, earliest, latest,
                                   monotonic() + 40, segments=segments, net=basis == "net")
    candidates = []
    for d, a, b in rows:
        periods = segments[d, a, b]
        for x in ([a] if basis == "net" else range(a, b - duration + 1, duration)):
            end = b if basis == "net" else x + duration
            net = sum(max(0, min(end, r) - max(x, l)) for l, r in periods)
            candidates.append(dict(day=str(d), start=clock(x), end=clock(end),
                                   minutes=net if basis == "net" else duration,
                                   netMinutes=net, elapsedMinutes=end - x))
    if basis == "net":
        candidates.sort(key=lambda row: (-row["netMinutes"], row["day"], row["start"]))
        best = {}
        for item in candidates:
            best.setdefault(item["day"], item)
        return dict(slots=list(best.values())[:limit], memberCount=count, outsideSemester=outside,
                    complete=not outside, more=len(best) > limit, timeBasis=basis,
                    scope="含本人。每天最长的完整空闲节次，按净时长排序，课间不计入，间隔超过20分钟分段。未发邀约。")
    candidates.sort(key=lambda s: (date.fromisoformat(s["day"]).weekday() >= 5,
                                    s["day"], s["start"]))
    # Prefer one slot per workday before offering a second on the same date.
    ranks = {}
    for candidate in candidates:
        d = candidate["day"]
        candidate["order"] = ranks.get(d, 0)
        ranks[d] = candidate["order"] + 1
    candidates.sort(key=lambda s: (date.fromisoformat(s["day"]).weekday() >= 5, s["order"]))
    for candidate in candidates:
        del candidate["order"]
    return dict(timeBasis=basis, slots=candidates[:limit], memberCount=count, outsideSemester=outside,
                complete=not outside, more=len(candidates) > limit,
                scope="含本人。工作日优先，同类日期先各推荐一个时段。按课表连续空闲节次计算，含不超过20分钟的课间，不代表私人安排，未发邀约。")


def plan(q, tasks, start, days, duration):
    instant = now()
    until = monotonic() + 40
    todo = []
    for tid in dict.fromkeys(tasks):
        data = q._snapshot(tid, None, None)
        r = data["round"]
        if data["task"]["status"] != "active" or not any(
            m["mine"] and m["active"] for m in data["members"]
        ):
            raise Problem(f"任务 #{tid} 未进行或本人不是当前执行人。")
        due = stamp(r["deadline"]) if r.get("deadline") else None
        todo.append((due, dict(taskId=tid, title=r["title"], roundId=r["id"],
                               deadline=due.isoformat() if due else None)))
    rows, outside, _ = windows(q, [], start, days, duration, "08:00", "22:00", until)
    todo.sort(key=lambda pair: (pair[0] is None, pair[0]))
    placed, skipped = [], []
    for due, task in todo:
        reason = "可核验的连续时间不足"
        if due and due <= instant:
            skipped.append(dict(task, reason="已逾期"))
            continue
        for i, (d, a, b) in enumerate(rows):
            end = datetime.combine(d, time.min, ZONE) + timedelta(minutes=a + duration)
            if due and end > due:
                reason = "截止前无合适时段"
                continue
            if a + duration <= b:
                placed.append(dict(task, **slot(d, a, duration)))
                rows[i] = (d, a + duration, b)
                break
        else:
            skipped.append(dict(task, reason=reason))
    return dict(proposals=placed, unscheduled=skipped, outsideSemester=outside, complete=not outside,
                scope="仅本人指定任务，每项一个建议工作时段。按截止时间优先，无期限最后。连续空闲节次含不超过20分钟的课间。未估计总工时，未写入日历、任务或课表。")
