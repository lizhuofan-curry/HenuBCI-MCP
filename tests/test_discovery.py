"""Exercise an actual stdio negotiation, without a real account or model."""
import asyncio
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client

import henubci
from server import make_server, TOOLS, TASK_TOOLS
from henubci_mcp.runtime.catalog import PROFILES
from henubci_mcp.runtime.discovery import CORE, CONTROLS, groups_for
from henubci_mcp.tasks.interactive import INTERACTIVE


class Discovery(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_refresh_and_cache(self):
        events = asyncio.Queue()

        async def notification(message):
            if isinstance(message, types.ServerNotification) and isinstance(
                message.root, types.ToolListChangedNotification
            ):
                events.put_nowait(message.root.method)

        params = StdioServerParameters(
            command=sys.executable,
            args=["-B", str(Path(__file__).resolve().parents[1] / "server.py"), "--dynamic", "--demo"],
        )
        async with stdio_client(params) as (reader, writer), ClientSession(
            reader, writer, message_handler=notification
        ) as client:
            init = await client.initialize()
            self.assertTrue(init.capabilities.tools.listChanged)

            async def visible():
                return {t.name: t for t in (await client.list_tools()).tools}

            async def run(name, **args):
                reply = await client.call_tool(name, args)
                self.assertFalse(reply.isError, reply.content)
                return reply.structuredContent

            self.assertEqual(set(await visible()), CORE | CONTROLS)
            info = await run("discover_tools", group="meeting")
            self.assertEqual(info["active"], "home")
            self.assertIn("find_meeting_slots", info["tools"])
            self.assertEqual(info["source"], "模拟数据")
            for method in ("load_tool_group", "discover_tools"):
                for group in ("assign", "delivery", "../", "unknown"):
                    self.assertTrue((await client.call_tool(method, {"group": group})).isError)
            self.assertTrue(events.empty())
            changed = await run("load_tool_group", group="meeting")
            self.assertTrue(changed["changed"])
            self.assertEqual(await asyncio.wait_for(events.get(), 3), "notifications/tools/list_changed")
            meeting = await visible()
            self.assertEqual(set(meeting), set(info["tools"]))
            for tool in ("find_common_free_time", "find_meeting_slots"):
                self.assertEqual(meeting[tool].inputSchema["properties"]["basis"]["default"], "net")
            self.assertFalse((await run("load_tool_group", group="meeting"))["changed"])
            diag = await run("diagnose_connection", client_tool_count=len(meeting))
            self.assertEqual(diag["result"]["registeredTools"], len(meeting))
            self.assertEqual(diag["result"]["activeGroup"], "meeting")
            self.assertFalse((await run("find_meeting_slots", member_ids=[2], minutes=95))["result"]["slots"])
            self.assertTrue(events.empty())
            await run("load_tool_group", group="evidence")
            await asyncio.wait_for(events.get(), 3)
            # A cached schema must not make a hidden tool callable, even before tools/list.
            self.assertTrue((await client.call_tool("find_meeting_slots", {"member_ids": [2]})).isError)
            self.assertNotIn("find_meeting_slots", await visible())
            self.assertEqual((await run("get_task_full_context", task_id=7))["result"]["task"]["id"], 7)
            await run("load_tool_group", group="home")
            await asyncio.wait_for(events.get(), 3)
            self.assertEqual(set(await visible()), CORE | CONTROLS)
            self.assertTrue(events.empty())

    async def test_stdio_switch_to_tasks_without_business_calls(self):
        params = StdioServerParameters(
            command=sys.executable,
            args=["-B", str(Path(__file__).resolve().parents[1] / "server.py"), "--dynamic", "--tasks"],
        )
        async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as client:
            await client.initialize()
            for group, shown, hidden in [
                ("meeting", "find_meeting_slots", "prepare_assign_task"),
                ("assign", "prepare_assign_task", "find_meeting_slots"),
                ("delivery", "prepare_review_result", "prepare_assign_task"),
                ("receipts", "get_operation_status", "prepare_review_result"),
                ("home", "discover_tools", "get_operation_status"),
            ]:
                reply = await client.call_tool("load_tool_group", {"group": group})
                self.assertFalse(reply.isError, reply.content)
                names = {tool.name for tool in (await client.list_tools()).tools}
                self.assertEqual(names, set(reply.structuredContent["tools"]))
                self.assertIn(shown, names)
                self.assertNotIn(hidden, names)

    async def test_all_tools_reachable_but_no_permissions_added(self):
        with patch("server.call_local") as bridge:
            for tasks in (False, True):
                svc = make_server(tasks=tasks, dynamic=True)
                self.assertEqual(len(svc._tool_manager.list_tools()), 5)
                expected = set(TOOLS)
                if tasks:
                    expected |= set(TASK_TOOLS) | set(INTERACTIVE)
                seen = set()
                for name, (_, group) in groups_for(tasks).items():
                    await svc.call_tool("load_tool_group", {"group": name})
                    visible = {t.name for t in await svc.list_tools()}
                    self.assertEqual(visible, CORE | CONTROLS | group)
                    seen.update(visible)
                self.assertEqual(seen - CONTROLS, expected)
            bridge.assert_not_called()

    async def test_switch_does_not_bypass_task_permission_or_leak_sessions(self):
        a = make_server(dynamic=True, tasks=True)
        b = make_server(dynamic=True, tasks=True)
        with patch("server.call_local", return_value={"error": "未授权"}) as bridge:
            await a.call_tool("load_tool_group", {"group": "meeting"})
            self.assertNotIn("prepare_assign_task", {t.name for t in await a.list_tools()})
            await a.call_tool("load_tool_group", {"group": "assign"})
            listed = {t.name: t for t in await a.list_tools()}
            self.assertFalse(listed["prepare_assign_task"].annotations.readOnlyHint)
            self.assertNotIn("request_henu_sync", listed)
            self.assertEqual({t.name for t in await b.list_tools()}, CORE | CONTROLS)
            for server, tool in [(b, "prepare_assign_task"), (a, "request_henu_sync")]:
                with self.assertRaises(ValueError):
                    await server.call_tool(tool, {})
            bridge.assert_not_called()
            with self.assertRaisesRegex(Exception, "未授权"):
                await a.call_tool("get_my_permissions", {})
            bridge.assert_called_once_with("get_my_permissions", {})
            await a.call_tool("load_tool_group", {"group": "home"})
            with self.assertRaises(ValueError):
                await a.call_tool("get_my_permissions", {})
            bridge.assert_called_once()

    async def test_static_unchanged(self):
        for name, group in PROFILES.items():
            svc = make_server(profile=name, tasks=name == "delivery")
            self.assertEqual({t.name for t in await svc.list_tools()}, group)
        for tasks, size in ((False, 45), (True, 89)):
            self.assertEqual(len(await make_server(tasks=tasks).list_tools()), size)
        with self.assertRaises(ValueError):
            make_server(dynamic=True, profile="daily")
        with self.assertRaises(ValueError):
            make_server(dynamic=True, tasks=True, demo=True)

    def test_local_configuration(self):
        def cli(*args):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(henubci.main(list(args)), 0)
            return json.loads(out.getvalue())
        data = cli("--demo", "config", "--dynamic")
        self.assertEqual(data["mcpServers"]["henubci_preview"]["args"][1:], ["--demo", "--dynamic"])
        self.assertNotIn("assign", cli("catalog", "--dynamic")["groups"])
        self.assertIn("assign", cli("catalog", "--dynamic", "--tasks")["groups"])
