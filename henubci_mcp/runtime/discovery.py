"""One dynamic tool view per stdio process. Never use this state for multi-user HTTP."""
import asyncio

from mcp.server.fastmcp import Context
from ..tasks.presentation import ConversationServer
from mcp.server.lowlevel import NotificationOptions
from mcp.server.stdio import stdio_server
from mcp.types import ToolAnnotations

from .catalog import COMMON, groups_for

CORE = COMMON | {"get_my_dashboard"}
CONTROLS = {"discover_tools", "load_tool_group"}
INSTRUCTIONS = (
    "先用 discover_tools 发现当前可用分组，按用户意图调用 load_tool_group，刷新工具列表后使用原生工具。"
    "切换只改变当前会话的工具视图，home 收起。宿主没有刷新则停止调用缺失工具，改用固定组合，例如 --profile meeting,evidence。"
)

class DiscoveryServer(ConversationServer):
    """Register business schemas on first use. Gate both list and execution after every switch."""

    def enable(self, tasks, demo, register, register_forms):
        from henubci_mcp.tasks.interactive import INTERACTIVE

        groups = groups_for(tasks)
        self.active = "home"
        self.visible = CORE | CONTROLS
        registered = set()
        lock = asyncio.Lock()
        source = "模拟数据" if demo else "本机会话"

        def ensure(names):
            missing = names - registered
            if missing.intersection(INTERACTIVE):
                # The form handlers share one pairing channel for this process.
                register_forms()
                registered.update(INTERACTIVE)
            for name in sorted(missing - registered):
                register(name)
                registered.add(name)

        ensure(CORE)

        def view(group):
            if group not in groups:
                raise ValueError("此模式没有该分组。请先调用 discover_tools。任务分组需单独以 --tasks 启动。")
            return CORE | CONTROLS | groups[group][1]

        @self.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False))
        def discover_tools(group: str = "") -> dict[str, object]:
            """查看场景摘要。可指定 group 查询名称清单，不切换、不读取个人数据。"""
            result = {"source": source, "active": self.active, "tasks": tasks}
            if group:
                result.update(group=group, tools=sorted(view(group)))
            else:
                result["groups"] = [
                    {"group": key, "purpose": text, "count": len(view(key))}
                    for key, (text, _) in groups.items()
                ]
            return result

        @self.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                              idempotentHint=True, openWorldHint=False))
        async def load_tool_group(group: str, ctx: Context) -> dict[str, object]:
            """按 discover_tools 的组名替换本机会话工具列表，home 收起。不授权、不生成草稿。切换后刷新 tools/list。"""
            async with lock:
                target = view(group)
                changed = self.active != group
                if changed:
                    ensure(target - CONTROLS)
                    self.active, self.visible = group, target
                    try:
                        session = ctx.session
                    except ValueError:  # In-process calls have no transport.
                        session = None
                    if session is not None:
                        await session.send_tool_list_changed()
                return {"source": source, "active": group, "changed": changed, "count": len(target),
                        "tools": sorted(target),
                        "next": "刷新 tools/list。若宿主不刷新，请勿重试业务操作，可配置固定分组 --profile meeting,evidence。"}

    async def list_tools(self):
        return [tool for tool in await super().list_tools() if tool.name in self.visible]

    async def call_tool(self, name, arguments):
        if name not in self.visible:
            raise ValueError("当前分组未加载此工具。请调用 discover_tools，不要重放业务操作。")
        return await super().call_tool(name, arguments)

    async def run_stdio_async(self):
        # FastMCP defaults to listChanged=false. Opt in only for this stdio entry.
        options = self._mcp_server.create_initialization_options(
            notification_options=NotificationOptions(tools_changed=True)
        )
        async with stdio_server() as (reader, writer):
            await self._mcp_server.run(reader, writer, options)
