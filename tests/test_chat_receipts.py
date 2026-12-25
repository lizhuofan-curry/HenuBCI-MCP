"""Offline stdio contract. No client UI, production account or decision endpoint."""
from contextlib import chdir
import json
from pathlib import Path
import shutil
import sys
import tempfile
import tomllib
import unittest
from uuid import uuid4

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from connect import bridge
from henubci_mcp.runtime.clients import render
from service import Queries

ROOT = Path(__file__).resolve().parents[1]


class ChatReceipts(unittest.IsolatedAsyncioTestCase):
    async def test_three_configurations(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        shutil.copytree(ROOT / "henubci_mcp", tmp / "henubci_mcp",
                        ignore=shutil.ignore_patterns("__pycache__"))
        for file in ("server.py", "connect.py", "service.py"):
            shutil.copy(ROOT / file, tmp)
        (tmp / ".venv").symlink_to(sys.prefix, target_is_directory=True)
        self.enterContext(chdir(tmp))
        # The fixture only reads pre-existing operations. Any other route or
        # field, including a chat-initiated decision, fails this test.
        calls = []
        states = {}

        def fixture(request):
            self.assertEqual((request.method, request.url.path), ("POST", "/api/mcp/tasks"))
            body = json.loads(request.content)
            calls.append(body)
            self.assertEqual(set(body), {"id", "method"})
            self.assertIn(body["method"], ("status", "preview"))
            key = body["id"]
            data = dict(operationId=key, action="create", state=states[key], result=None)
            if states[key] == "pending" and body["method"] == "preview":
                data["preview"] = {"task": {"title": "模拟周报", "kind": "assigned"}}
            if states[key] == "declined":
                data["result"] = {"declined": True}
            return httpx.Response(200, json={"data": data})

        client = self.enterContext(httpx.Client(base_url="https://fixture.invalid",
                                                transport=httpx.MockTransport(fixture)))
        queries = Queries(client, 1)
        queries.task_proposals = True
        self.enterContext(bridge(queries))
        for name in ("codex", "dsh", "antigravity"):
            with self.subTest(client=name):
                config = render(tmp, client=name, tasks=True, profile="chat")
                if name == "codex":
                    launch = tomllib.loads(config)["mcp_servers"]["henubci_preview"]
                elif name == "dsh":
                    launch = json.loads(config)[0]["insert"][0]["config"]
                else:
                    launch = json.loads(config)["mcpServers"]["henubci_preview"]
                params = StdioServerParameters(command=launch["command"], args=launch["args"])
                async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as session:
                    hello = await session.initialize()
                    self.assertIn("不展示卡片", hello.instructions)
                    tools = {t.name: t for t in (await session.list_tools()).tools}
                    self.assertFalse(tools["decide_operation_in_chat"].annotations.readOnlyHint)
                    self.assertTrue(tools["decide_operation_in_chat"].annotations.destructiveHint)
                    self.assertIn("prepare_create_task", tools)
                    self.assertIn("get_my_schedule", tools)
                    self.assertFalse(any("confirmation" in n or n.startswith("request_") for n in tools))

                    async def read(tool, key, **args):
                        result = await session.call_tool(tool, {"operation_id": key, **args})
                        self.assertFalse(result.isError, result.content)
                        data = result.structuredContent["result"]
                        self.assertEqual(data["operationId"], key)
                        self.assertEqual(data["state"], states[key])
                        return data

                    a, b, c = [str(uuid4()) for _ in range(3)]
                    states.update(dict.fromkeys((a, b, c), "pending"))
                    calls.clear()
                    result = await read("decide_operation_in_chat", a, decision="decline")
                    self.assertIn("模拟周报", result["chatConfirmation"])
                    self.assertTrue(result["requiresIndependentConfirmation"])
                    # Simulate a later independent decline, never let chat change state.
                    states[a] = "declined"
                    result = await read("get_operation_status", a)
                    self.assertTrue(result["result"]["declined"])
                    held = await read("decide_operation_in_chat", b, decision="cancel")
                    self.assertNotIn("confirmationUrl", held)
                    await read("get_operation_status", b)
                    timed = await read("wait_operation_result", c, seconds=0)
                    self.assertTrue(timed["waitTimedOut"])
                    await read("get_operation_status", c)
                    states[c] = "expired"
                    expired = await read("get_operation_status", c)
                    self.assertNotIn("confirmationUrl", expired)
                    self.assertEqual(calls, [{"method": "preview", "id": a}] +
                                     [{"method": "status", "id": k} for k in (a, b, b, c, c, c)])
