"""Drafts and receipts. Direct creation requires an explicit short-lived grant."""

import re
import time

from .summary import pending_summary
from .language import Names, candidates, deadline_at, roster
from .business import Work, Course, Messages, Steps, GroupChange, Replacement
from typing import Annotated, Literal
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, validate_call

from henubci_mcp.attachments.local_files import Problem

ID = Annotated[int, Field(strict=True, gt=0, le=9007199254740991)]
Key = Annotated[
    str,
    Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"),
]
Targets = Annotated[list[ID], Field(max_length=200)]
Files = Annotated[list[Key], Field(max_length=5)]
Text = Annotated[str, Field(min_length=1, max_length=20000)]
ChatDecision = Literal["accept", "decline", "cancel"]
TASK_TOOLS = {}


def _resolve_deadline(value):
    try:
        return deadline_at(value)
    except (ValueError, OverflowError):
        raise Problem("未生成草稿。请说明截止日期和具体时刻，例如下周五下午五点。") from None


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    member_id: ID
    description: Text


def task_tool(fn):
    TASK_TOOLS[fn.__name__] = validate_call(fn)
    return fn


def chat_active(q):
    grant = getattr(q, "chat_grant", None)
    return (isinstance(grant, str) and bool(re.fullmatch(r"[0-9]{13}\.[a-f0-9]{64}", grant))
            and int(grant[:13]) > time.time() * 1000)


def chat_channel(q):
    return getattr(q, "chat_client", None) if chat_active(q) else None


def send(q, method, **body):
    try:
        headers = {}
        channel = chat_channel(q)
        direct = method == "chat"
        if channel and (direct or method == "permissions" or
                        (method == "prepare" and body["input"]["action"] == "create")):
            headers = {"x-henubci-chat-grant": q.chat_grant, "x-henubci-chat-client": channel}
        if direct and not headers:
            raise Problem("对话授权已失效，请按原编号查看回执。")
        response = q.client.post(
            "/api/mcp/chat" if direct else "/api/mcp/tasks",
            json=body if direct else {"method": method, **body},
            headers=headers, follow_redirects=False,
        )
        if response.status_code == 401:
            q._authorize(response)
        if response.status_code != 200:
            if response.headers.get("content-type", "").startswith("application/json"):
                error = response.json()
                raise Problem(
                    f"{error.get('code', 'INVALID')}: {error.get('message', '操作未完成')}"
                )
            raise Problem("站点没有启用任务预览，未调用其他写接口。")
        result = response.json()["data"]
        if not isinstance(result, dict):
            raise ValueError
        proof = result.pop("chatTicket", None)
        if proof and headers and method == "prepare" and result.get("state") == "pending":
            validate_receipt(result, body["id"])
            if (result.get("action") == "create" and isinstance(result.get("preview"), dict)
                    and result["preview"] and isinstance(proof, str)
                    and re.fullmatch("[0-9a-f]{64}", proof)):
                if len(q.chat_tickets) >= 128:
                    q.chat_tickets.pop(next(iter(q.chat_tickets)))
                q.chat_tickets[body["id"]] = (channel, proof, result["chatExpiresAt"])
        return result
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        if method == "chat":
            raise Problem(f"提交结果未知，请仅查询原操作 {body['id']}，不要重发决定或新建草稿。") from exc
        if method == "prepare":
            raise Problem(
                f"预览结果未知，请用 get_operation_status 查询 {body['id']}，勿重新创建。"
            ) from exc
        raise Problem("无法核验站点响应，请稍后查询状态。") from exc


def chat_decision(q, key, decision):
    """Only an opted-in bridge with the original connection's proof can submit."""
    channel = chat_channel(q)
    ticket = q.chat_tickets.get(key) if channel else None
    if ticket and ticket[0] == channel and (decision != "cancel" or getattr(q, "remote_chat", False)):
        result = operation(q, "chat", key, choice=decision, proof=ticket[1])
        if result["state"] == "pending":
            if decision == "cancel" and result.get("chatDecision") == "cancel":
                return chat_handoff(result, decision)
            raise Problem("尚未取得最终回执，请按原编号查询。")
        return result
    current = operation(q, "status" if decision == "cancel" else "preview", key)
    return chat_handoff(current, decision)


def chat_handoff(current, decision):
    if current["state"] != "pending":
        return {**current, "notice": "原操作已经结束，未重复执行。"}
    if decision == "cancel":
        current.pop("confirmationUrl", None)
        current.pop("chatConfirmation", None)
        return {**current, "chatDecision": decision, "notice": "⏸️ 已暂缓，草稿保留至到期。"}
    if not isinstance(current.get("preview"), dict) or not current["preview"]:
        raise Problem("未收到完整预览，请按原编号核对。")
    choice = "确认" if decision == "accept" else "拒绝"
    return {
        **current,
        "chatDecision": decision,
        "requiresIndependentConfirmation": True,
        "notice": f"尚未{choice}。请本人打开确认页核对后选择「{choice}」，再查原回执。",
    }


def operation(q, method, key, **args):
    data = send(q, method, id=key, **args)
    validate_receipt(data, key)
    if data["state"] == "pending":
        data["confirmationUrl"] = str(q.client.base_url.join("/mcp/confirm/" + key))
        channel = chat_channel(q)
        entry = q.chat_tickets.get(key) if channel else None
        if entry and entry[0] == channel:
            data.update(chatExecution=True, chatExpiresAt=entry[2], requiresIndependentConfirmation=False)
        describe_pending(data)
    return data


def validate_receipt(data, key):
    if not isinstance(data, dict) or not key or data.get("operationId") != key or data.get("state") not in (
        "pending",
        "declined",
        "done",
        "expired",
    ):
        raise Problem("返回的操作或状态不匹配，请核对。")


def describe_pending(data):
    data["chatConfirmation"] = pending_summary(data)
    if data.get("chatExecution"):
        data.pop("confirmationUrl", None)
        data["notice"] = ("请展示完整摘要，等待本人下一条明确回复。仅原连接可提交决定。"
                          if data.get("preview") else "只查到状态，需先展示原编号完整预览。")
    else:
        data["notice"] = "请直接展示对话摘要和确认页链接。本人在网站核对并选择，聊天回复不会提交决定。"


def prepare(q, key, **payload):
    return operation(q, "prepare", key or str(uuid4()), input=payload)


def targets(member_ids, group_ids, assignments):
    result = dict(directIds=member_ids, groupIds=group_ids or [])
    if assignments is not None:
        result["personalAssignments"] = [
            dict(studentId=a.member_id, description=a.description) for a in assignments
        ]
    return result


class Actions:
    @task_tool
    def list_project_groups(self, name: Annotated[str, Field(min_length=1, max_length=40)] | None = None) -> dict:
        """列出项目小组、内部成员编号和本人管理权限。省略学号。传 name 时只返回匹配小组名与编号。"""
        if name is not None:
            return {"groups": candidates(self, "group", name)[:10]}
        return {
            "groups": [
                {
                    "id": g["id"],
                    "name": g["name"],
                    "canManage": g["canManage"],
                    "members": [
                        {k: m[k] for k in ("studentId", "name", "role")}
                        for m in g["members"]
                    ],
                }
                for g in self._read("groups")
            ]
        }

    @task_tool
    def list_unbound_attachments(
        self, offset: Annotated[int, Field(strict=True, ge=0, le=999999999)] = 0
    ) -> dict:
        """列出本人未关联文件，每页最多 50 项，hasMore 为真时 offset 加 50。删除后从头刷新。"""
        return self._read("task-files", offset=offset)

    @task_tool
    def prepare_group_change(
        self, change: GroupChange, request_id: Key | None = None
    ) -> dict:
        """小组管理预览。创建传 name，其余传 group_id。改名加 name，增删成员、转让组长加 student_id。"""
        return prepare(self, request_id, action="group", change=change.wire())

    @task_tool
    def prepare_schedule_import(
        self,
        courses: Annotated[list[Course], Field(min_length=1, max_length=200)],
        request_id: Key | None = None,
    ) -> dict:
        """完整覆盖本人当前学期课表，确认才创建版本，未列课程将移除。只传结构化课程，不收密码。"""
        return prepare(
            self,
            request_id,
            action="scheduleImport",
            courses=[c.wire() for c in courses],
        )

    @task_tool
    def prepare_replace_task(
        self, task_id: ID, task: Replacement, request_id: Key | None = None
    ) -> dict:
        """发布者综合编辑任务，完整替换要求、类型、附件、交付方式、名单及分工。核对可能开启的新轮次。"""
        return prepare(
            self, request_id, action="replaceTask", taskId=task_id, task=task.wire()
        )

    @task_tool
    def prepare_create_work(self, record: Work, request_id: Key | None = None) -> dict:
        """预览新增本人工作记录。按网站规则对其他成员可见。"""
        return prepare(
            self, request_id, action="workCreate", record=record.model_dump()
        )

    @task_tool
    def prepare_update_work(
        self, record_id: ID, record: Work, request_id: Key | None = None
    ) -> dict:
        """完整替换本人工作记录，核对原内容、状态和修订号。"""
        return prepare(
            self,
            request_id,
            action="workUpdate",
            recordId=record_id,
            record=record.model_dump(),
        )

    @task_tool
    def prepare_delete_work(self, record_id: ID, request_id: Key | None = None) -> dict:
        """预览删除本人的指定工作记录。"""
        return prepare(self, request_id, action="workDelete", recordId=record_id)

    @task_tool
    def prepare_create_course(
        self, course: Course, request_id: Key | None = None
    ) -> dict:
        """预览新增本人课程，传实际教学周数组，周一为 1。"""
        return prepare(self, request_id, action="courseCreate", course=course.wire())

    @task_tool
    def prepare_update_course(
        self, course_id: ID, course: Course, request_id: Key | None = None
    ) -> dict:
        """完整替换本人课程。先查 get_week_schedule，保留未修改字段。"""
        return prepare(
            self,
            request_id,
            action="courseUpdate",
            courseId=course_id,
            course=course.wire(),
        )

    @task_tool
    def prepare_delete_course(
        self, course_id: ID, request_id: Key | None = None
    ) -> dict:
        """预览删除本人的单门课程。"""
        return prepare(self, request_id, action="courseDelete", courseId=course_id)

    @task_tool
    def prepare_read_notifications(
        self, ids: Messages, request_id: Key | None = None
    ) -> dict:
        """预览将本人已加载的指定消息标记已读，一次最多 50 项。"""
        return prepare(self, request_id, action="notificationsRead", ids=ids)

    @task_tool
    def prepare_delete_notifications(
        self, ids: Messages, request_id: Key | None = None
    ) -> dict:
        """预览删除本人已加载的指定已读消息。混入未读或非本人消息整组拒绝。"""
        return prepare(self, request_id, action="notificationsDelete", ids=ids)

    @task_tool
    def prepare_workflow(self, steps: Steps, request_id: Key | None = None) -> dict:
        """组合 2 到 8 个独立操作，整组预览、本人一次核对。分工替换完整名单，同一任务仅一次。"""
        return prepare(
            self, request_id, action="workflow", steps=[s.wire() for s in steps]
        )

    @task_tool
    def get_my_permissions(self) -> dict:
        """查询本人可用的任务操作及确认要求。不能代替逐任务检查。"""
        data = send(self, "permissions")
        if "mcpContractVersion" in data:
            self.server_contract_version = data["mcpContractVersion"]
        return {
            **data,
            "approvalOrigin": str(self.client.base_url).rstrip("/"),
        }

    @task_tool
    def get_delivery_plan(self, task_id: ID) -> dict:
        """只读当前轮和权限，给出可提交、分工、领取和逐版本验收建议。无预览、无执行。"""
        from .coordination import delivery
        return delivery(self, task_id)

    @task_tool
    def get_task_actions(self, task_id: ID) -> dict:
        """查当前任务可提交、分配、验收、完成和重开权限及本人可验收的最新版编号。先检查名单。"""
        return send(self, "actions", taskId=task_id)

    @task_tool
    def prepare_create_task(
        self,
        title: Annotated[str, Field(min_length=1, max_length=120)],
        description: Text,
        member_ids: Targets | None = None,
        deadline: str | None = None,
        delivery: Literal["individual", "shared"] = "individual",
        kind: Literal["assigned", "announcement"] = "assigned",
        capacity: Annotated[int, Field(strict=True, ge=1, le=1000)] | None = None,
        group_ids: Targets | None = None,
        assignments: list[Assignment] | None = None,
        file_ids: Files | None = None,
        request_id: Key | None = None,
        member_names: Names | None = None,
        group_names: Names | None = None,
    ) -> dict:
        """仅预览。指定任务需要成员或小组。可领取的公告用 kind=announcement，可不指定成员，可设 capacity 人数上限，不选小组。北京时间截止，也可用带时区的 ISO 时间。附件限本人已上传编号。可用 member_names、group_names 代替对应编号。只有唯一全名自动匹配。"""
        if kind == "announcement" and (group_ids or group_names):
            return {"state": "needs_input", "field": "group", "executed": False,
                    "notice": "公告不能指定小组。请选择预先加入的成员，或留空让成员自行领取。"}
        if kind == "assigned" and capacity is not None:
            return {"state": "needs_input", "field": "capacity", "executed": False,
                    "notice": "指定任务不设人数上限。要改为可领取的公告，还是保留指定任务并去掉上限？"}
        resolved = roster(self, member_ids, group_ids, member_names, group_names, allow_empty=kind == "announcement")
        if isinstance(resolved, dict):
            return resolved
        member_ids, group_ids = resolved
        if capacity is not None and len(set(member_ids)) > capacity:
            return {"state": "needs_input", "field": "capacity", "executed": False,
                    "notice": "预先加入的成员已超过公告人数上限，请调整名单或上限。"}
        deadline = _resolve_deadline(deadline)
        task = dict(
            title=title,
            description=description,
            deadline=deadline,
            delivery=delivery,
            kind=kind,
            capacity=capacity,
            fileIds=file_ids or [],
            **targets(member_ids, group_ids, assignments),
        )
        return prepare(self, request_id, action="create", task=task)

    @task_tool
    def prepare_assign_task(
        self,
        task_id: ID,
        member_ids: Targets | None = None,
        group_ids: Targets | None = None,
        assignments: list[Assignment] | None = None,
        request_id: Key | None = None,
        member_names: Names | None = None,
        group_names: Names | None = None,
    ) -> dict:
        """发布者预览替换完整名单，非追加。先查 get_task_actions，保留不变的成员和小组。省略分工沿用保留者，空列表清除。 可用 member_names、group_names 代替对应编号。只有唯一全名自动匹配。"""
        resolved = roster(self, member_ids, group_ids, member_names, group_names)
        if isinstance(resolved, dict):
            return resolved
        member_ids, group_ids = resolved
        return prepare(
            self,
            request_id,
            action="assign",
            taskId=task_id,
            targets=targets(member_ids, group_ids, assignments),
        )

    @task_tool
    def prepare_submit_result(
        self,
        task_id: ID,
        body: Annotated[str, Field(max_length=20000)] = "",
        links: list[str] | None = None,
        file_ids: Files | None = None,
        request_id: Key | None = None,
    ) -> dict:
        """预览本人在当前轮的新成果版本。不提交，不读取本机路径。"""
        return prepare(
            self,
            request_id,
            action="submit",
            taskId=task_id,
            body=body,
            links=links or [],
            fileIds=file_ids or [],
        )

    @task_tool
    def prepare_review_result(
        self,
        task_id: ID,
        submission_id: ID,
        decision: Literal["approve", "return"],
        reason: Annotated[str, Field(max_length=2000)] = "",
        request_id: Key | None = None,
    ) -> dict:
        """发布者预览通过或退回指定最新版。退回必填原因。提示是否会自动完成。"""
        return prepare(
            self,
            request_id,
            action="review",
            taskId=task_id,
            submissionId=submission_id,
            decision=decision,
            reason=reason,
        )

    @task_tool
    def prepare_complete_task(self, task_id: ID, request_id: Key | None = None) -> dict:
        """仅在明确要求手动完成时预览整轮结束。列出未提交人员，不代替验收。"""
        return prepare(self, request_id, action="complete", taskId=task_id)

    @task_tool
    def prepare_reopen_task(
        self,
        task_id: ID,
        deadline: str | None,
        claims_open: Annotated[bool, Field(strict=True)] = False,
        request_id: Key | None = None,
    ) -> dict:
        """仅发布者可预览重开已撤销或已完成的任务。先查 canReopen。截止支持明天下午五点或带时区的 ISO 时间，无截止传 null。仅公告可显式恢复领取。原轮历史保留，新一轮需重新提交验收。"""
        deadline = _resolve_deadline(deadline)
        actions = send(self, "actions", taskId=task_id)
        if "canReopen" not in actions:
            raise Problem("此站点尚未支持 MCP 重开，请使用网站任务详情。")
        if actions.get("canReopen") is not True:
            raise Problem("仅发布者可重开已撤销或已完成的任务。")
        return prepare(
            self,
            request_id,
            action="reopen",
            taskId=task_id,
            deadline=deadline,
            claimsOpen=claims_open,
        )

    @task_tool
    def prepare_edit_task(
        self,
        task_id: ID,
        title: Annotated[str, Field(min_length=1, max_length=120)] | None = None,
        description: Text | None = None,
        request_id: Key | None = None,
    ) -> dict:
        """发布者预览修改标题或要求。未提供的字段、原附件和分工保持不变。"""
        changes = {
            k: v
            for k, v in (("title", title), ("description", description))
            if v is not None
        }
        if not changes:
            raise Problem("请至少指定标题或正文。")
        return prepare(self, request_id, action="edit", taskId=task_id, **changes)

    @task_tool
    def prepare_change_deadline(
        self, task_id: ID, deadline: str | None, request_id: Key | None = None
    ) -> dict:
        """预览修改截止时间。使用北京时间如明天下午五点或带时区的 ISO 时间，明确取消截止时传 null。"""
        deadline = _resolve_deadline(deadline)
        return prepare(
            self, request_id, action="deadline", taskId=task_id, deadline=deadline
        )

    @task_tool
    def prepare_change_delivery(
        self,
        task_id: ID,
        delivery: Literal["individual", "shared"],
        request_id: Key | None = None,
    ) -> dict:
        """预览修改交付方式。已有成果时将开启新轮，须重新提交。"""
        return prepare(
            self, request_id, action="delivery", taskId=task_id, delivery=delivery
        )

    @task_tool
    def prepare_set_capacity(
        self,
        task_id: ID,
        capacity: Annotated[int, Field(strict=True, ge=1, le=1000)] | None,
        request_id: Key | None = None,
    ) -> dict:
        """公告发布者调整人数上限。明确取消上限时传 null。"""
        return prepare(
            self, request_id, action="capacity", taskId=task_id, capacity=capacity
        )

    @task_tool
    def prepare_cancel_task(self, task_id: ID, request_id: Key | None = None) -> dict:
        """仅在本人明确要求时预览撤销整个任务。停止提交，保留历史。"""
        return prepare(self, request_id, action="cancel", taskId=task_id)

    @task_tool
    def prepare_claim_task(self, task_id: ID, request_id: Key | None = None) -> dict:
        """预览由当前登录成员本人领取公告。"""
        return prepare(self, request_id, action="claim", taskId=task_id)

    @task_tool
    def prepare_close_claims(self, task_id: ID, request_id: Key | None = None) -> dict:
        """预览停止公告领取。若已全部验收通过会自动完成。"""
        return prepare(self, request_id, action="close", taskId=task_id)

    @task_tool
    def list_pending_operations(self) -> dict:
        """仅列出本次登录的有效待确认操作，不返回确认凭据。"""
        return send(self, "history", pending=True, offset=0)

    @task_tool
    def decide_operation_in_chat(
        self, operation_id: Key, decision: ChatDecision
    ) -> dict:
        """仅在完整展示原草稿后，本人下一条明确回复确认、拒绝或暂缓时调用。chatExecution 为 true 时 accept 会实际发布并可能通知成员，decline 作废，cancel 暂缓。其他草稿仍需独立确认。"""
        return chat_decision(self, operation_id, decision)

    @task_tool
    def get_operation_history(
        self, offset: Annotated[int, Field(strict=True, ge=0, le=100000)] = 0
    ) -> dict:
        """本次登录的操作和回执，每页最多 20 项，按 nextOffset 翻页。"""
        return send(self, "history", pending=False, offset=offset)

    @task_tool
    def prepare_attachment_upload(self) -> dict:
        """给本人打开网站选取附件的入口。不会自动读取或上传文件，上传后使用网站返回的编号。"""
        send(self, "permissions")
        return {
            "uploadUrl": str(self.client.base_url.join("/mcp/files")),
            "notice": "请本人选择并确认上传，使用返回的附件编号生成预览。未关联附件需本人按需清理。",
        }

    @task_tool
    def get_operation_preview(self, operation_id: Key) -> dict:
        """在发起会话重新核对本人待确认内容。状态变化需重新预览。"""
        return operation(self, "preview", operation_id)

    @task_tool
    def get_operation_status(self, operation_id: Key) -> dict:
        """查询发起会话的操作回执。只有 done 表示已执行。超时先查询，不盲重试。"""
        return operation(self, "status", operation_id)


def dispatch_action(q, name, args):
    if not getattr(q, "task_proposals", False):
        return {
            "error": "当前连接未启用任务预览。请核对登录端版本和授权。"
        }
    try:
        return {"data": TASK_TOOLS[name](q, **args)}
    except (ValidationError, ValueError, TypeError):
        return {"error": "参数无效，检查内部编号、确认编号、时间和字段。"}
