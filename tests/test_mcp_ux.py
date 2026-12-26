"""Unit tests for structured errors, launcher paths, trimmed instructions, and MCP progress."""

from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import server
from henubci_mcp.runtime.errors import make_error


class StructuredErrorsTest(unittest.TestCase):
    def test_make_error_defaults_and_optional_next_action(self):
        err = make_error("连接失败", code="bridge_disconnected")
        self.assertEqual(err, {
            "error": "连接失败",
            "code": "bridge_disconnected",
            "retryable": False,
        })
        self.assertIn("error", err)
        self.assertNotIn("next_action", err)

        retryable = make_error(
            "超时",
            code="bridge_timeout",
            retryable=True,
            next_action="run_launcher",
        )
        self.assertEqual(retryable, {
            "error": "超时",
            "code": "bridge_timeout",
            "retryable": True,
            "next_action": "run_launcher",
        })

    def test_call_local_invalid_decision_returns_structured_error(self):
        reply = server.call_local("decide_operation_in_chat", {"decision": "invalid", "operation_id": "op-1"})
        self.assertIn("error", reply)
        self.assertEqual(reply["code"], "invalid_decision")
        self.assertFalse(reply["retryable"])
        self.assertEqual(reply["next_action"], "check_arguments")

    def test_bridge_errors_use_updated_launcher_paths_and_structure(self):
        fake_sock = MagicMock()
        fake_sock.__enter__.return_value = fake_sock
        fake_sock.connect.side_effect = FileNotFoundError("no socket")

        with patch("server.socket.socket", return_value=fake_sock):
            reply = server._call_bridge("get_my_dashboard", {})
        self.assertEqual(reply["code"], "bridge_disconnected")
        self.assertTrue(reply["retryable"])
        self.assertEqual(reply["next_action"], "run_launcher")
        self.assertIn("launchers/登录.command", reply["error"])

        with patch("server.socket.socket", return_value=fake_sock):
            status = server._call_bridge("get_connection_status", {})
        self.assertTrue(status["localFailure"])
        self.assertIn("launchers/登录.command", status["data"]["message"])

        fake_sock.connect.side_effect = TimeoutError("timed out")
        with patch("server.socket.socket", return_value=fake_sock):
            timeout_reply = server._call_bridge("get_my_dashboard", {})
        self.assertEqual(timeout_reply["code"], "bridge_timeout")
        self.assertTrue(timeout_reply["retryable"])

    def test_bridge_lost_proposal_receipt_uses_updated_cli_launcher_path(self):
        fake_sock = MagicMock()
        fake_sock.__enter__.return_value = fake_sock
        fake_sock.makefile.side_effect = TimeoutError("read timed out")

        with patch("server.socket.socket", return_value=fake_sock):
            reply = server._call_bridge(
                "prepare_create_task",
                {"title": "测试", "request_id": "req-123"},
            )
        self.assertEqual(reply["code"], "proposal_receipt_missing")
        self.assertFalse(reply["retryable"])
        self.assertEqual(reply["next_action"], "get_operation_status")
        self.assertIn("./launchers/henubci.command result req-123", reply["error"])

    def test_bridge_lost_chat_decision_receipt_is_structured(self):
        fake_sock = MagicMock()
        fake_sock.__enter__.return_value = fake_sock
        fake_sock.connect.side_effect = TimeoutError("timed out")

        with patch("server.socket.socket", return_value=fake_sock):
            reply = server._call_bridge(
                "decide_operation_in_chat",
                {"operation_id": "op-42", "decision": "accept"},
                chat_client="client-1",
            )
        self.assertEqual(reply["code"], "decision_receipt_missing")
        self.assertFalse(reply["retryable"])
        self.assertEqual(reply["next_action"], "get_operation_status")
        self.assertIn("op-42", reply["error"])


class ProgressAndInstructionsTest(unittest.IsolatedAsyncioTestCase):
    async def test_slow_tools_expose_context_param_without_leaking_schema(self):
        mcp = server.make_server(demo=True)
        tools_by_name = {t.name: t for t in mcp._tool_manager.list_tools()}
        listed_by_name = {t.name: t for t in await mcp.list_tools()}

        self.assertEqual(tools_by_name["find_meeting_slots"].context_kwarg, "ctx")
        self.assertNotIn("ctx", listed_by_name["find_meeting_slots"].inputSchema.get("properties", {}))
        self.assertIsNone(tools_by_name["get_my_dashboard"].context_kwarg)

    async def test_progress_notifications_and_safe_noop(self):
        mcp = server.make_server(demo=True)
        tool = mcp._tool_manager.get_tool("find_meeting_slots")

        # 1. Mock ctx with async report_progress
        ctx = SimpleNamespace(report_progress=AsyncMock())
        out = await tool.fn(member_ids=[2], minutes=60, ctx=ctx)
        self.assertEqual(out["source"], "模拟数据")
        self.assertEqual(ctx.report_progress.await_count, 2)
        first_call = ctx.report_progress.await_args_list[0].args
        second_call = ctx.report_progress.await_args_list[1].args
        self.assertEqual(first_call[:2], (0, 1))
        self.assertEqual(second_call[:2], (1, 1))

        # 2. Missing ctx (None)
        out_none = await tool.fn(member_ids=[2], minutes=60, ctx=None)
        self.assertEqual(out_none["source"], "模拟数据")

        # 3. Mock ctx without report_progress attribute
        out_plain = await tool.fn(member_ids=[2], minutes=60, ctx=object())
        self.assertEqual(out_plain["source"], "模拟数据")

        # 4. Failing report_progress (e.g., outside an active MCP request)
        broken_ctx = SimpleNamespace(
            report_progress=AsyncMock(side_effect=ValueError("Context is not available outside of a request"))
        )
        out_broken = await tool.fn(member_ids=[2], minutes=60, ctx=broken_ctx)
        self.assertEqual(out_broken["source"], "模拟数据")

        # 5. Calling through FastMCP.call_tool directly (no active request session)
        _, structured = await mcp.call_tool("find_meeting_slots", {"member_ids": [2], "minutes": 60})
        self.assertEqual(structured["source"], "模拟数据")

    def test_trimmed_instructions_keep_safety_boundaries(self):
        default_mcp = server.make_server(demo=True)
        for phrase in ("不展示卡片", "北京时间", "模拟数据", "preview_attachment", "download_attachment", "task_ids"):
            self.assertIn(phrase, default_mcp.instructions)

        chat_mcp = server.make_server(tasks=True, profile="chat")
        for phrase in (
            "不展示卡片",
            "chatConfirmation",
            "confirmationUrl",
            "done",
            "chatExecution=true",
            "decide_operation_in_chat",
            "get_operation_status",
        ):
            self.assertIn(phrase, chat_mcp.instructions)


if __name__ == "__main__":
    unittest.main()
