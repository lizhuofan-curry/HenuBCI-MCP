"""Opt-in proposal tools. The only endpoint this module calls cannot confirm."""

from datetime import datetime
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
TASK_TOOLS = {}


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    member_id: ID
    description: Text


def task_tool(fn):
    TASK_TOOLS[fn.__name__] = validate_call(fn)
    return fn


def send(q, method, **body):
    try:
        response = q.client.post(
            "/api/mcp/tasks", json={"method": method, **body}, follow_redirects=False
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
        return result
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        if method == "prepare":
            raise Problem(
                f"预览结果未知，请用 get_operation_status 查询 {body['id']}，勿重新创建。"
            ) from exc
        raise Problem("无法核验站点响应，请稍后查询状态。") from exc


def operation(q, method, key, **args):
    data = send(q, method, id=key, **args)
    if data.get("operationId") != key or data.get("state") not in (
        "pending",
        "declined",
        "done",
        "expired",
    ):
        raise Problem("返回的操作或状态不匹配，请核对。")
    if data["state"] == "pending":
        data["confirmationUrl"] = str(q.client.base_url.join("/mcp/confirm/" + key))
        data["notice"] = (
            "未执行。本人可在已配对的客户端、独立终端或浏览器核对后决定。不要向 AI 发送凭据。"
        )
    return data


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
    def list_project_groups(self) -> dict:
        """列出项目小组、内部成员编号和本人管理权限。省略学号。"""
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
        return {
            **send(self, "permissions"),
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
        member_ids: Targets,
        deadline: str | None = None,
        delivery: Literal["individual", "shared"] = "individual",
        kind: Literal["assigned", "announcement"] = "assigned",
        capacity: Annotated[int, Field(strict=True, ge=1, le=1000)] | None = None,
        group_ids: Targets | None = None,
        assignments: list[Assignment] | None = None,
        file_ids: Files | None = None,
        request_id: Key | None = None,
    ) -> dict:
        """预览新任务，不发布。使用已核实的内部成员编号和带时区的 ISO 截止时间。附件限本人已上传编号。"""
        if deadline is not None and datetime.fromisoformat(deadline).tzinfo is None:
            raise Problem("截止时间需带时区，例如 2027-01-05T20:00:00+08:00。")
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
        member_ids: Targets,
        group_ids: Targets,
        assignments: list[Assignment] | None = None,
        request_id: Key | None = None,
    ) -> dict:
        """发布者预览替换完整名单，非追加。先查 get_task_actions，保留不变的成员和小组。省略分工沿用保留者，空列表清除。"""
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
        """仅发布者可预览重开已撤销或已完成的任务。先查 canReopen。截止时间用带时区的 ISO 时间，无截止传 null。仅公告可显式恢复领取。原轮历史保留，新一轮需重新提交验收。"""
        if deadline is not None and datetime.fromisoformat(deadline).tzinfo is None:
            raise Problem("截止时间需带时区，无截止时间请传 null。")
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
        """预览修改截止时间。使用带时区的 ISO 时间，明确取消截止时传 null。"""
        if deadline is not None and datetime.fromisoformat(deadline).tzinfo is None:
            raise Problem("截止时间需带时区。")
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
            "error": "任务预览未开启。请本人在终端用 ./henubci.command login --tasks 明确开启。"
        }
    try:
        return {"data": TASK_TOOLS[name](q, **args)}
    except (ValidationError, ValueError, TypeError):
        return {"error": "参数无效，检查内部编号、确认编号、时间和字段。"}
