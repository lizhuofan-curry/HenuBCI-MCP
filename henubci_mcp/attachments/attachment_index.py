"""Session-only search. The membership and task manifest must be fresh on every call."""

from difflib import unified_diff
import hashlib
import json
import re
import sqlite3
import time
from weakref import finalize
import httpx
from henubci_mcp.attachments.document_reader import read_document
from henubci_mcp.attachments.local_files import Problem, TTL

MAX_INDEX = 4 * 1024 * 1024


class SessionIndex:
    def __init__(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        self._close = finalize(self, self.db.close)
        self.db.execute("PRAGMA temp_store=MEMORY")
        self.db.execute(
            "CREATE TABLE pages (key TEXT PRIMARY KEY, at REAL, size INTEGER, meta TEXT, body TEXT)"
        )
        try:
            self.db.execute("CREATE VIRTUAL TABLE ft USING fts5(body,tokenize='trigram',detail=none)")
            self.fts = True
        except sqlite3.OperationalError:
            self.fts = False

    def close(self):
        self._close()

    def prune(self):
        for (row,) in self.db.execute(
            "SELECT rowid FROM pages WHERE at<=?", (time.monotonic() - TTL,)
        ).fetchall():
            self.drop(row)

    def drop(self, row):
        if self.fts:
            self.db.execute("DELETE FROM ft WHERE rowid=?", (row,))
        self.db.execute("DELETE FROM pages WHERE rowid=?", (row,))

    def status(self):
        self.prune()
        n, size = self.db.execute("SELECT count(*),coalesce(sum(size),0) FROM pages").fetchone()
        return dict(indexSections=n, indexTextBytes=size, indexEngine="fts5" if self.fts else "literal")

    def get(self, key):
        self.prune()
        row = self.db.execute("SELECT rowid,meta FROM pages WHERE key=?", (key,)).fetchone()
        return (row[0], json.loads(row[1])) if row else (None, None)

    def add(self, key, meta, text):
        size = len(text.encode())
        n, used = self.db.execute("SELECT count(*),coalesce(sum(size),0) FROM pages").fetchone()
        while n >= 256 or used + size > MAX_INDEX:
            row, length = self.db.execute("SELECT rowid,size FROM pages ORDER BY at LIMIT 1").fetchone()
            self.drop(row)
            n -= 1
            used -= length
        row = self.db.execute(
            "INSERT INTO pages VALUES (?,?,?,?,?)", (key, time.monotonic(), size, json.dumps(meta), text)
        ).lastrowid
        if self.fts:
            self.db.execute(
                "INSERT INTO ft(rowid,body) VALUES (?,?)",
                (row, text.lower().translate(str.maketrans({"ı": "i", "ſ": "s"}))),
            )
        return row

    def candidates(self, row, term):
        # Only a safe 3-character literal prefix is used as a filter. Always verify exact offsets.
        prefix = term[:3].lower()
        if self.fts and re.fullmatch(r"[一-鿿0-9a-z]{3}", prefix):
            if not self.db.execute(
                "SELECT 1 FROM ft WHERE rowid=? AND ft MATCH ?", (row, '"' + prefix + '"')
            ).fetchone():
                return ""
        return self.db.execute("SELECT body FROM pages WHERE rowid=?", (row,)).fetchone()[0]


def section(q, item, page, ocr, keyword):
    db = q.files.search_index()
    args = item["arguments"]
    key = json.dumps([args["task_id"], item["id"], item["name"], item["size"], page, ocr])
    row, meta = db.get(key)
    reused = row is not None
    if not reused:
        raw = q._content(args["task_id"], item)
        ext = item["name"].rpartition(".")[-1].lower()
        result = read_document(raw, ext, page, 0, 1, ocr)
        part = result["sections"][0]
        text = part.pop("text")
        meta = dict(label=part["label"], method=part["method"], total=result["totalSections"])
        if result["issues"]:
            return meta, None, False
        if result["next"] and result["next"]["start"] == page:
            return (
                dict(meta, long=True),
                "",
                False,
            )  # long section is searched by the streaming reader below
        row = db.add(key, meta, text)
    return meta, db.candidates(row, keyword), reused


def manifest(q, tid, rid, before):
    """Read a bounded set of fresh pages, merging repeated file IDs within it."""
    items = {}
    for count in range(1, 11):
        listing = q.list_task_attachments(tid, rid or None, before or None)
        rounds = sorted(listing["rounds"], key=lambda r: r["number"], reverse=True)
        historical = [r["id"] for r in rounds[1:]]
        if rid and rid not in historical:
            raise Problem("轮次已变化，请重新搜索。")
        for item in listing["attachments"]:
            if rid and item["source"] != "task":
                continue  # submissions are already included in cross-round pages
            ref = {k: item[k] for k in ("source", "roundNumber", "version", "submissionId") if k in item}
            entry = items.setdefault(item["id"], dict(item, references=[]))
            if ref not in entry["references"]:
                entry["references"].append(ref)
        if not rid and listing["nextBefore"]:
            nxt = listing["nextBefore"]
            if before and nxt >= before:
                raise Problem("成果游标异常。")
            before = nxt
            continue
        before = 0
        pos = historical.index(rid) + 1 if rid else 0
        if pos == len(historical):
            return list(items.values()), count, None
        rid = historical[pos]
    return list(items.values()), count, (rid, before)


def search(q, keyword, task_ids, all_tasks, before_task, cursor, ocr):
    from .local_files import AccessProblem

    if len(keyword) > 100 or not q.files or not keyword.strip() or "\x00" in keyword:
        raise Problem("需要本机目录及有效关键词。")
    if bool(task_ids) == all_tasks or (before_task and not all_tasks):
        raise Problem("请指定任务编号列表，或在用户明确要求全站范围时单独使用 all_tasks=true。")
    next_batch = None
    if all_tasks:
        page = q.search_tasks(before=before_task)
        task_ids = [t["id"] for t in page["tasks"][:3]]
        if len(page["tasks"]) > 3 or page["nextBefore"]:
            next_batch = dict(before_task=task_ids[-1])
    ids = list(dict.fromkeys(task_ids))
    tag = hashlib.sha256(
        json.dumps([q.files.account, ids, keyword, ocr, before_task]).encode()
    ).hexdigest()[:20]
    state = [0, 0, 0, 0, 1, 0, 0]
    if cursor:
        try:
            token, *state = cursor.split(".")
            state = list(map(int, state))
            if token != tag or len(state) != 7 or not all(0 <= i <= 9007199254740991 for i in state):
                raise ValueError
            if state[0] >= len(ids) or state[4] < 1 or state[5] > 10485760:
                raise ValueError
        except ValueError:
            raise Problem("范围、关键词或游标改变，请重新搜索。")
    ti, rid, before, fi, pg, offset, anchor = state
    pattern = re.compile(re.escape(keyword), re.I)
    out = dict(
        taskIds=ids,
        matches=[],
        issues=[],
        manifestPages=0,
        sectionsRead=0,
        indexHits=0,
        scope="只搜指定范围的任务及各轮成果。续查保留原参数并合并 next，汇总每段 issues 后再判断有无遗漏。",
    )
    started = time.monotonic()

    def finish(resume=None):
        out["next"] = (
            dict(cursor=".".join([tag, *map(str, resume)]), before_task=before_task)
            if resume
            else dict(next_batch, cursor=None)
            if next_batch
            else None
        )
        out["complete"] = not (cursor or before_task or out["issues"] or out["next"])
        return out

    while ti < len(ids):
        if out["manifestPages"] >= 10 or time.monotonic() - started > 15:
            return finish((ti, rid, before, fi, pg, offset, anchor))
        tid = ids[ti]
        files, count, more = manifest(q, tid, rid, before)
        out["manifestPages"] += count
        current = int(hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()[:13], 16)
        if anchor and anchor != current:
            raise Problem("附件清单已变化，请从头查询。")
        anchor = current
        if fi > len(files):
            raise Problem("附件列表改变，请从头查询。")
        while fi < len(files):
            if (
                out["sectionsRead"] >= 16
                or len(out["issues"]) >= 20
                or (out["sectionsRead"] and time.monotonic() - started > 15)
            ):
                return finish((ti, rid, before, fi, pg, offset, anchor))
            item = files[fi]
            ref = {
                k: item[k]
                for k in ("name", "source", "roundNumber", "version", "arguments", "references")
                if k in item
            }
            ref.update(taskId=tid, fileId=item["id"], section=pg)
            try:
                if item.get("unavailable"):
                    raise Problem("附件不可用")
                meta, body, hit = section(q, item, pg, ocr, keyword)
                out["sectionsRead"] += 1
                out["indexHits"] += int(hit)
                ref.update(label=meta["label"], method=meta["method"])
                if item["name"].lower().endswith(".pdf"):
                    ref["page"] = pg
                if body is None:
                    out["issues"].append(dict(ref, reason=meta["method"]))
                elif body == "" and meta.get("long"):
                    data = q.search_attachment_content(
                        **item["arguments"], keyword=keyword, start=pg, offset=offset, limit=1, ocr=ocr
                    )
                    for m in data["matches"]:
                        if len(out["matches"]) >= 30:
                            return finish((ti, rid, before, fi, pg, m["offset"], anchor))
                        out["matches"].append(dict(ref, **m))
                    if data["next"] and data["next"]["start"] == pg:
                        return finish((ti, rid, before, fi, pg, data["next"]["offset"], anchor))
                else:
                    for m in pattern.finditer(body, offset):
                        if len(out["matches"]) >= 30:
                            return finish((ti, rid, before, fi, pg, m.start(), anchor))
                        out["matches"].append(
                            dict(
                                ref,
                                offset=m.start(),
                                snippet=body[max(0, m.start() - 70) : m.end() + 70],
                            )
                        )
                if pg < meta["total"]:
                    pg, offset = pg + 1, 0
                    continue
            except AccessProblem:
                raise
            except (Problem, httpx.HTTPError) as e:
                out["issues"].append(
                    dict(ref, reason=str(e) if isinstance(e, Problem) else "附件请求失败")
                )
            fi, pg, offset = fi + 1, 1, 0
        fi, anchor = 0, 0
        if more:
            rid, before = more
            continue
        ti, rid, before = ti + 1, 0, 0
    return finish()


def compare(q, left, right, ocr):
    def get(ref):
        doc = q.read_attachment_text(**ref.model_dump(exclude_none=True), limit=8, ocr=ocr)
        lines = []
        for section in doc["sections"]:
            lines.append("[" + section["label"] + "]")
            lines.extend(section["text"].splitlines())
        info = {
            k: doc[k]
            for k in ("name", "fileId", "taskId", "issues", "next", "totalSections", "complete")
        }
        return info, lines

    a, first = get(left)
    b, second = get(right)
    # Bound quadratic work on pathological documents.
    if len(first) > 600 or len(second) > 600:
        raise Problem("行数过多，请用 read_attachment_text 分节核对。")
    diff = "\n".join(unified_diff(first, second, fromfile="left", tofile="right", lineterm=""))
    complete = a["complete"] and b["complete"]
    return dict(
        left=a,
        right=b,
        diff=diff[:10000],
        truncated=len(diff) > 10000,
        complete=complete,
        sameText=(first == second if complete else None),
        scope="比较每侧前8节、12000字符以内的提取文字及节标签。未读全时不可断定全文一致。",
    )
