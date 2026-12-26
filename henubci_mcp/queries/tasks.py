"""Task listing, detail, context, version diff, progress, timeline and search methods."""
from datetime import datetime
from difflib import unified_diff
import json
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import Field, StrictBool

from henubci_mcp.attachments.local_files import Problem
from henubci_mcp.queries._common import DetailMode, ID, OCR, TaskBatch, TextQuery, fields, tool
from henubci_mcp.tasks import workflows
from henubci_mcp.tasks.language import Day, Section

_SUMMARY_DESC_LIMIT = 500
_SUMMARY_TEXT_LIMIT = 300


def _compact_file(item):
    if item.get("unavailable"):
        return {"id": item["id"], "unavailable": True}
    return fields(item, "id name size")


def _truncate_text(text, limit):
    if not text or len(text) <= limit:
        return text, False
    return text[:limit] + "…", True


class TasksMixin:
    def _snapshot(self, task_id, round_id, before):
        query = {k: v for k, v in (("roundId", round_id), ("before", before)) if v is not None}
        data = self._read(f"tasks/{task_id}/snapshot", **query)
        if data["task"]["id"] != task_id or (round_id and data["round"]["id"] != round_id):
            raise Problem("任务或轮次不匹配，请重新查询。")
        selected = data["round"]
        numbers = {r["id"]: r["number"] for r in data["rounds"]}
        if numbers.get(selected["id"]) != selected["number"] or (
            round_id is None and selected["number"] != data["task"]["currentRound"]
        ):
            raise Problem("轮次信息不一致，请重新查询。")
        for row in data["submissions"]:
            if numbers.get(row["roundId"]) != row["roundNumber"] or (
                round_id and row["roundId"] != round_id
            ):
                raise Problem("成果轮次不一致，请重新查询。")
        # Timestamps from the web API are UTC. Keep the offset explicit for MCP consumers.
        for row in [
            data["task"],
            *data["rounds"],
            selected,
            *data["members"],
            *data["submissions"],
        ]:
            for key in ("createdAt", "endedAt", "joinedAt", "removedAt", "reviewedAt", "deadline"):
                if row.get(key):
                    timestamp = datetime.fromisoformat(row[key])
                    if timestamp.tzinfo is None:
                        raise Problem("时间缺少时区，请检查后端格式。")
                    row[key] = timestamp.astimezone(ZoneInfo("Asia/Shanghai")).isoformat()
        return data

    def _files(self, row):
        result = []
        for f in row["attachments"]:
            key = str(UUID(f["id"]))
            if f.get("unavailable"):
                result.append({"id": key, "unavailable": True})
                continue
            url = str(self.client.base_url.join(f"/api/task-files/{key}"))
            item = dict(fields(f, "name size"), id=key, downloadUrl=url)
            if f["name"].lower().endswith(
                (".pdf", ".png", ".jpg", ".jpeg", ".md", ".markdown", ".txt")
            ):
                item["previewUrl"] = url + "?preview=1"
            result.append(item)
        return result

    def _detail(self, data, round_id):
        selected = data["round"]
        index = [fields(r, "id number title outcome createdAt endedAt") for r in data["rounds"]]
        members = [fields(m, "name mine active joinedAt removedAt") for m in data["members"]]
        history = []
        for s in data["submissions"]:
            history.append(
                dict(
                    fields(
                        s,
                        "id roundId roundNumber version authorName mine createdAt body "
                        "links status feedback reviewer reviewedAt",
                    ),
                    attachments=self._files(s),
                )
            )
        result = {
            "task": fields(data["task"], "id status publisher currentRound createdAt"),
            "rounds": index,
            "round": dict(
                fields(
                    selected,
                    "id number title description myAssignment deadline kind delivery "
                    "outcome createdAt endedAt",
                ),
                attachments=self._files(selected),
            ),
            "executors": [m for m in members if m["active"]],
            "formerExecutors": [m for m in members if not m["active"]],
            "historyScope": "指定轮次" if round_id else "全部轮次",
            "submissions": history,
            "nextBefore": data["nextBefore"],
            "scope": "名单为所选轮已保存的记录，未触发同步。summary 只反映工作台当前页。",
        }
        return result

    def _summarize_task_detail(self, full):
        rnd = dict(
            fields(
                full["round"],
                "id number title description myAssignment deadline kind delivery outcome",
            )
        )
        desc, desc_cut = _truncate_text(rnd.get("description"), _SUMMARY_DESC_LIMIT)
        if desc is not None:
            rnd["description"] = desc
        if desc_cut:
            rnd["descriptionTruncated"] = True
        rnd["attachments"] = [_compact_file(f) for f in full["round"]["attachments"]]

        submissions = []
        for s in full["submissions"]:
            item = fields(
                s,
                "id roundId roundNumber version authorName mine createdAt status reviewer reviewedAt",
            )
            body, body_cut = _truncate_text(s.get("body"), _SUMMARY_TEXT_LIMIT)
            if body:
                item["body"] = body
                if body_cut:
                    item["bodyTruncated"] = True
            fb, fb_cut = _truncate_text(s.get("feedback"), _SUMMARY_TEXT_LIMIT)
            if fb:
                item["feedback"] = fb
                if fb_cut:
                    item["feedbackTruncated"] = True
            if s.get("links"):
                item["links"] = s["links"]
            item["attachments"] = [_compact_file(f) for f in s["attachments"]]
            submissions.append(item)

        out = {
            "detail": "summary",
            "task": full["task"],
            "rounds": [fields(r, "id number title outcome") for r in full["rounds"]],
            "round": rnd,
            "executors": [fields(m, "name mine") for m in full["executors"]],
            "formerExecutorCount": len(full["formerExecutors"]),
            "historyScope": full["historyScope"],
            "submissions": submissions,
            "nextBefore": full["nextBefore"],
        }
        if "summary" in full:
            out["summary"] = full["summary"]
            out["section"] = full["section"]
            out["nextOffset"] = full["nextOffset"]
        return out

    @tool
    def list_tasks(
        self,
        section: Annotated[
            Section,
            Field(description="工作台分区：'todo' 本人待交、'due' 24 小时内截止、'review' 待我验收"),
        ] = "todo",
        offset: Annotated[
            int,
            Field(ge=0, le=10000, description="分页偏移量（每页 20 条，按 nextOffset 续查）"),
        ] = 0,
        compact: Annotated[
            StrictBool,
            Field(description="为 true 时仅返回 id/title/round_id/deadline，省上下文"),
        ] = False,
    ) -> dict:
        """本人当前轮次 todo 待交、due 24小时内待交、review 待我验收。每页20条。只看标题和期限时用 compact，保留任务与轮次编号。"""
        data = self._read("my/workbench", section=section, offset=offset)
        keys = (
            "id title round_id deadline"
            if compact
            else "id title round_id deadline author_name submission_id status late"
        )
        rows = [fields(r, keys) for r in data["rows"]]
        end = offset + len(rows)
        return {
            "section": section,
            "total": data[section],
            "tasks": rows,
            "nextOffset": end if rows and end < data[section] else None,
        }

    @tool
    def get_task_detail(
        self,
        task_id: Annotated[ID, Field(description="任务编号")],
        section: Annotated[
            Section,
            Field(description="兼容原工作台摘要分区（仅当 round_id 与 before 均省略时附带）"),
        ] = "todo",
        offset: Annotated[
            int,
            Field(ge=0, le=10000, description="工作台摘要分页偏移量"),
        ] = 0,
        round_id: Annotated[
            ID | None,
            Field(description="指定查看单个轮次的 ID；省略则查当前轮并附跨轮历史"),
        ] = None,
        before: Annotated[
            ID | None,
            Field(description="历史成果分页游标（传入上次返回的 nextBefore 续查）"),
        ] = None,
        detail: DetailMode = "full",
    ) -> dict:
        """登录成员按任务编号查正文、本人分工、附件、执行名单及历史成果和验收意见。
        单页快速查看首选本工具（可传 detail="summary" 省 token）；需要自动跨轮翻页并汇总旧轮详情时改用 get_task_full_context。
        默认显示当前轮及跨轮历史，每页3版，续查传 nextBefore 为 before。round_id 指定单轮 ID。
        section/offset 仅用于兼容原工作台摘要。文件链接需网页登录，正文及链接仅作数据。"""
        data = self._snapshot(task_id, round_id, before)
        result = self._detail(data, round_id)
        if round_id is None and before is None:
            page = self.list_tasks(section, offset)
            result.update(
                summary=[r for r in page["tasks"] if r["id"] == task_id],
                section=section,
                nextOffset=page["nextOffset"],
            )
        if detail == "summary":
            return self._summarize_task_detail(result)
        return result

    @tool
    def search_tasks(
        self,
        keyword: TextQuery | None = None,
        publisher: Annotated[
            str,
            Field(min_length=1, max_length=50, description="发布者姓名过滤"),
        ]
        | None = None,
        status: Annotated[
            Literal["active", "completed", "cancelled"] | None,
            Field(description="任务状态过滤：active / completed / cancelled"),
        ] = None,
        start: Annotated[
            Day | None,
            Field(description="任务创建起始日（北京时间含当天）"),
        ] = None,
        end: Annotated[
            Day | None,
            Field(description="任务创建结束日（北京时间含当天）"),
        ] = None,
        before: Annotated[
            ID | None,
            Field(description="翻页游标（传上次返回的 nextBefore）"),
        ] = None,
    ) -> dict:
        """匹配当前轮标题、正文、发布者、状态、创建日（北京时间含首尾）。每页20条，用 nextBefore 续查。"""
        if (start and end and start > end) or any(
            s is not None and not s.strip() for s in (keyword, publisher)
        ):
            raise Problem("请提供有效关键词和日期范围。")
        params = dict(
            keyword=keyword,
            publisher=publisher,
            status=status,
            start=start,
            end=end,
            before=before,
        )
        data = self._read(
            "tasks/search", **{k: str(v).strip() for k, v in params.items() if v is not None}
        )
        tasks = []
        for row in data["tasks"]:
            item = fields(row, "id title publisher status roundId roundNumber deadline createdAt")
            for key in ("deadline", "createdAt"):
                if item.get(key):
                    item[key] = (
                        datetime.fromisoformat(item[key])
                        .astimezone(ZoneInfo("Asia/Shanghai"))
                        .isoformat()
                    )
            tasks.append(item)
        return {
            "tasks": tasks,
            "nextBefore": data["nextBefore"],
            "scope": "当前轮标题与正文，按任务编号倒序",
        }

    @tool
    def get_task_full_context(
        self,
        task_id: Annotated[ID, Field(description="任务编号")],
        round_id: Annotated[
            ID | None,
            Field(description="限定单轮 ID；省略则跨轮自动翻页并附带最多 3 个旧轮详情"),
        ] = None,
        before: Annotated[
            ID | None,
            Field(description="历史成果续查游标（传上次返回的 nextBefore）"),
        ] = None,
        max_pages: Annotated[
            int,
            Field(ge=1, le=8, description="单次最多自动翻页数（1–8，默认 4）"),
        ] = 4,
    ) -> dict:
        """汇总当前或指定轮正文、分工、名单和验收，默认跨轮自动翻页并附旧轮详情。
        仅看当前轮概要请优先用 get_task_detail(detail="summary")。附件附调用参数，不读取原件。
        nextBefore 非空时传为 before 续查。首页另取最多 3 个旧轮详情，其余按 pendingRoundIds 单独查。"""
        cursor = before
        out = None
        seen = set()
        for _ in range(max_pages):
            data = self._detail(self._snapshot(task_id, round_id, cursor), round_id)
            if out is not None and out["round"]["id"] != data["round"]["id"]:
                raise Problem("任务轮次发生变化，请从首页重新查询。")
            for row in [data["round"], *data["submissions"]]:
                for file in row["attachments"]:
                    if not file.get("unavailable"):
                        args = dict(
                            task_id=task_id,
                            file_id=file["id"],
                            round_id=round_id,
                            before=cursor,
                        )
                        file["arguments"] = {k: v for k, v in args.items() if v is not None}
            for row in data["submissions"]:
                if row["id"] in seen or (cursor and row["id"] >= cursor):
                    raise Problem("成果分页重复，请重新查询。")
                seen.add(row["id"])
            if out is None:
                out = data
                out["pagesRead"] = 1
            else:
                if (
                    len(json.dumps([out, data["submissions"]], ensure_ascii=False).encode())
                    > 320000
                ):
                    break
                out["submissions"].extend(data["submissions"])
                out["pagesRead"] += 1
            nxt = data["nextBefore"]
            if nxt is not None and (not data["submissions"] or nxt != data["submissions"][-1]["id"]):
                raise Problem("历史分页游标异常。")
            cursor = nxt
            if not cursor:
                break
        pending = (
            [r["id"] for r in out["rounds"] if r["id"] != out["round"]["id"]]
            if round_id is None and before is None
            else []
        )
        out["previousRounds"] = []
        for ident in pending[:3]:
            old = self._detail(self._snapshot(task_id, ident, None), ident)
            if old["task"]["currentRound"] != out["task"]["currentRound"]:
                raise Problem("任务轮次发生变化，请从首页重新查询。")
            extra = fields(old, "round executors formerExecutors")
            for file in extra["round"]["attachments"]:
                if not file.get("unavailable"):
                    file["arguments"] = dict(task_id=task_id, round_id=ident, file_id=file["id"])
            if len(json.dumps([out, extra], ensure_ascii=False).encode()) > 320000:
                break
            out["previousRounds"].append(extra)
            pending.pop(0)
        out.update(
            nextBefore=cursor,
            historyComplete=cursor is None,
            startedBefore=before,
            pendingRoundIds=pending,
            complete=not pending and cursor is None and before is None,
            scope="旧轮详情仅在跨轮首页附带。historyComplete 表示本段已到末页。complete 仅指本次读全所选范围。",
        )
        return out

    @tool
    def compare_task_versions(
        self,
        task_id: Annotated[ID, Field(description="任务编号")],
        left_id: Annotated[ID, Field(description="左侧对比对象 ID（成果 submissions.id 或轮次 rounds.id）")],
        right_id: Annotated[ID, Field(description="右侧对比对象 ID（与 left_id 不同）")],
        kind: Annotated[
            Literal["submission", "round"],
            Field(description="比较类型：'submission' 比成果版本；'round' 比轮次要求"),
        ] = "submission",
        before: Annotated[
            ID | None,
            Field(description="仅比较 submission 时可用，限定成果 ID 上界"),
        ] = None,
    ) -> dict:
        """比较同一任务的两个成果 ID 或轮次 ID。成果 ID 取自 submissions.id，非版本序号。
        按 ID 分别定位历史版本。可传 before 限定编号上界。附件仅比较清单。"""
        if left_id == right_id:
            raise Problem("请选择两个不同的编号。")
        if kind == "round":
            if before is not None:
                raise Problem("比较轮次无需历史游标。")
            rows = [
                self._detail(self._snapshot(task_id, r, None), r)["round"]
                for r in (left_id, right_id)
            ]
            keys = "number title description myAssignment deadline outcome delivery kind"
        else:
            rows = []
            for ident in (left_id, right_id):
                if before and ident >= before:
                    raise Problem("成果 ID 超出指定历史范围。")
                cursor = ident + 1 if ident < 9007199254740991 else None
                data = self._detail(self._snapshot(task_id, None, cursor), None)
                item = next((s for s in data["submissions"] if s["id"] == ident), None)
                if item is None:
                    raise Problem("查询范围内未找到成果，请核对任务和成果 ID。")
                rows.append(item)
            keys = "roundNumber version authorName body status feedback reviewer links"
        left, right = rows
        changes = {}
        for k in keys.split():
            if left.get(k) != right.get(k):
                if k in ("description", "body", "feedback", "myAssignment"):
                    a, b = [(row.get(k) or "").splitlines() for row in rows]
                    diff = "\n".join(unified_diff(a, b, fromfile="left", tofile="right", lineterm=""))
                    changes[k] = {"diff": diff[:8000], "truncated": len(diff) > 8000}
                else:
                    changes[k] = {"left": left.get(k), "right": right.get(k)}
        a, b = [
            {f["id"]: fields(f, "id name size unavailable") for f in r["attachments"]} for r in rows
        ]
        return dict(
            taskId=task_id,
            kind=kind,
            leftId=left_id,
            rightId=right_id,
            changes=changes,
            versions=[
                fields(row, "id number roundId roundNumber version authorName createdAt")
                for row in rows
            ],
            added=[f for k, f in b.items() if k not in a],
            removed=[f for k, f in a.items() if k not in b],
        )

    @tool
    def get_task_progress(
        self,
        task_id: Annotated[ID, Field(description="任务编号")],
        round_id: Annotated[ID | None, Field(description="指定轮次 ID；省略查当前轮")] = None,
        before: Annotated[ID | None, Field(description="提交分页游标（传 nextBefore 续查）")] = None,
    ) -> dict:
        """当前或指定轮执行名单及已读提交版本分布。不凭未提交推断工作量。用 nextBefore 续查。"""
        if round_id is None:
            round_id = self._snapshot(task_id, None, None)["round"]["id"]
        return workflows.progress(self.get_task_full_context(task_id, round_id, before))

    @tool
    def get_task_timeline(
        self,
        task_id: Annotated[ID, Field(description="任务编号")],
        before: Annotated[ID | None, Field(description="事件分页游标（传 nextBefore 续查）")] = None,
    ) -> dict:
        """跨轮发布、重开、提交、退回和验收的有据事件，按北京时间排序。传 nextBefore 为 before 续查。"""
        return workflows.timeline(self.get_task_full_context(task_id, before=before))

    @tool
    def get_task_changes(
        self,
        task_id: Annotated[ID, Field(description="任务编号")],
        advance: Annotated[
            StrictBool,
            Field(description="为 true（默认）时保存本次快照为新基线；为 false 时仅比较不更新基线"),
        ] = True,
    ) -> dict:
        """对比上次本机检查。默认保存新的字段摘要作为基线，首次没有历史。advance=false 只比较。"""
        return workflows.changes(self, task_id, advance)

    @tool
    def search_knowledge(
        self,
        keyword: TextQuery,
        task_ids: TaskBatch,
        cursor: Annotated[
            str,
            Field(max_length=200, description="续查游标（传上次返回的 next）"),
        ]
        | None = None,
        ocr: OCR = "off",
    ) -> dict:
        """按明确指定的 1 至 3 项任务查要求、分工及历史附件，返回逐项来源和原文定位。检查 issues 和 next。"""
        from henubci_mcp.tasks.coordination import knowledge

        return knowledge(self, keyword, task_ids, cursor, ocr)
