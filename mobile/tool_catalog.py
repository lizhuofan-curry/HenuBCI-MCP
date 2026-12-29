"""MCP tool definitions and one stateless application per permitted scope."""
import time
from contextlib import AsyncExitStack
from dataclasses import replace
from typing import Annotated

from mcp.server.fastmcp import Context
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field

from henubci_mcp.remote_catalog import SUPPORTED
from henubci_mcp.tasks.language import Section
from henubci_mcp.tasks.presentation import ConversationServer

from .app import Page
from .claude_auth import RESOURCE, SCOPE


READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
DRAFT = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
)


TOOL_NAMES = {
    "summary": "get_my_task_summary", "courses": "get_today_courses", "members": "find_executor",
    "draft": "prepare_task", "operation": "get_task_receipt",
}
OUTCOMES = {
    "pending": "待确认", "done": "已执行", "declined": "已拒绝",
    "expired": "已过期", "unverified": "未核实", "needs_input": "待补充",
}


def record_call(grant, tool, result=None):
    """Never retain original arguments, response bodies or exceptions."""
    if tool not in SUPPORTED:
        return
    label = "失败"
    if isinstance(result, dict) and "error" not in result:
        label = OUTCOMES.get(result.get("state"), "成功")
        if result.get("state") == "pending":
            if result.get("timedOut"):
                label = "等待超时"
            elif result.get("chatDecision") == "cancel":
                label = "已暂缓"
    grant.recent.append((time.time(), tool, label))


def build_tools(host, resource=RESOURCE, *, general=False, previews=True, workspace=False, chat=False, library=False):
    from henubci_mcp.guides import instructions, register_guides
    from henubci_mcp.remote_catalog import BASIC, QUERIES, LEGACY_DRAFT, EXTRA, CHAT_TOOLS
    visible = set(BASIC) if general else {"get_my_task_summary"}
    if library:
        from henubci_mcp.queries.library import LIBRARY
        visible.update(LIBRARY)
    if workspace:
        visible.update(QUERIES)
    if chat:
        visible.update(CHAT_TOOLS)
    if previews:
        visible.update(LEGACY_DRAFT)
        if workspace:
            visible.update(EXTRA)
    server = ConversationServer(
        "HenuBCI" if general else "HenuBCI · Claude",
        stateless_http=True,
        json_response=True,
        streamable_http_path=resource,
        log_level="ERROR",
        instructions=(instructions(visible, remote=True, previews=previews or chat)
                      + "远程连接无需安装本地程序。按北京时间回答。"
                      + ("" if chat else "仅允许查询。" if not previews else
                         "仅在明确要求时准备草稿。展示确认链接，不得访问或代确认。只有 done 回执表示发布成功。")),
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[host],
            allowed_origins=["https://" + host, "https://claude.ai"],
        ),
    )

    @server.tool(annotations=READ)
    async def get_my_task_summary(
        ctx: Context,
        section: Section = "todo",
        offset: Annotated[int, Field(ge=0, le=10000, strict=True)] = 0,
    ) -> dict[str, object]:
        """本人待交 todo、未来 24 小时截止 due 或待我验收 review，每页 20 项，按 nextOffset 续查。"""
        return await ctx.request_context.request.state.call(
            "summary", Page(section=section, offset=offset)
        )

    if general:
        @server.tool(annotations=READ)
        async def get_today_courses(
            ctx: Context,
            offset: Annotated[int, Field(ge=0, le=10000, strict=True)] = 0,
        ) -> dict[str, object]:
            """北京时间今日本人课程，每页最多 20 节。"""
            return await ctx.request_context.request.state.call("courses", offset)

    if general:
        register_guides(server, visible, remote=True, previews=previews or chat)
    if workspace or library:
        from .business import register
        register(server, previews, READ, DRAFT, chat=chat, library=library)

    if not previews:
        return server.streamable_http_app()

    @server.tool(annotations=READ)
    async def find_executor(ctx: Context, name: str) -> dict[str, object]:
        """按执行人完整姓名精确核对，不得枚举。重名请在网站处理。"""
        return await ctx.request_context.request.state.call("members", name)

    @server.tool(annotations=DRAFT)
    async def prepare_task(
        ctx: Context,
        title: Annotated[str, Field(min_length=1, max_length=120)],
        description: Annotated[str, Field(min_length=1, max_length=4000)],
        executor_names: Annotated[list[str], Field(min_length=1, max_length=8)],
        deadline: str | None = None,
    ) -> dict[str, object]:
        """仅本人明确要求布置时生成指定成员各自提交的预览。填完整姓名，截止时间用北京时间如明天下午五点或含时区 ISO 8601，未指定可留空。必须展示确认链接，未确认不算发布。"""
        return await ctx.request_context.request.state.call(
            "draft", title, description, executor_names, deadline
        )

    @server.tool(annotations=READ)
    async def get_task_receipt(ctx: Context, operation_id: str) -> dict[str, object]:
        """查询本次授权创建的预览回执。只有 done 表示已发布。"""
        return await ctx.request_context.request.state.call("operation", operation_id)

    return server.streamable_http_app()


class ToolCatalog:
    """Only build exactly the profiles advertised by the active provider."""

    def __init__(self, host, resource, choices):
        self.choices = choices
        if choices is None:
            self.apps = {SCOPE: build_tools(host, resource)}
        else:
            self.apps = {}
            for scope in choices.values():
                allowed = scope.split()
                self.apps[scope] = build_tools(
                    host, resource, general=True, previews="tasks:prepare" in allowed,
                    library="knowledge:read" in allowed,
                    workspace="workspace:read" in allowed, chat="tasks:chat" in allowed,
                )

    def select(self, grant, *, read_only=False):
        if grant.scope not in self.apps:
            return None
        if read_only and self.choices is not None and "knowledge:read" not in grant.scope.split():
            # An explicit read-only header must narrow both tool discovery and
            # the authorization seen by dispatch, without mutating the grant.
            choice = "workspace" if "workspace:read" in grant.scope.split() else "read"
            grant = replace(grant, scope=self.choices[choice], chat=None)
        return self.apps[grant.scope], grant

    async def lifespan(self, scope, receive, send):
        # The first Starlette app owns the ASGI lifecycle handshake. All other
        # stateless managers must be running before it reports startup.
        main, *others = self.apps.values()
        async with AsyncExitStack() as stack:
            for app in others:
                await stack.enter_async_context(app.router.lifespan_context(app))
            return await main(scope, receive, send)
