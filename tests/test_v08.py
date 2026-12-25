import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

import httpx
from pydantic import ValidationError

from connect import explain_failure
from henubci import parse
from henubci_mcp.attachments.local_files import Problem
from henubci_mcp.tasks.approval import File, terminal_decision, terminal_upload, visible
from henubci_mcp.tasks.interactive import INTERACTIVE, Decision, Pair, form_decision, wait_result
from server import make_server
from service import Queries, dispatch


class TestInteraction(unittest.TestCase):
    def test_form_distinguishes_missing_input_from_cancellation(self):
        schema = Decision.model_json_schema()["properties"]["suffix"]
        self.assertEqual((schema["minLength"], schema["maxLength"]), (6, 6))
        key = "00000000-0000-4000-8000-000000abc123"
        for action, value, checked, expected in (
            ("accept", "", True, "empty_suffix"),
            ("accept", "  ", True, "empty_suffix"),
            ("accept", "abc123", False, "unchecked"),
            ("accept", "abcdef", True, "suffix_mismatch"),
            ("accept", " abc123", True, "suffix_mismatch"),
            ("cancel", "abc123", True, "form_cancelled"),
        ):
            answer = Mock(action=action, data=Decision(suffix=value, approve=checked))
            choice, issue = form_decision(answer, key)
            self.assertEqual((choice, issue[0]), ("cancel", expected))
            self.assertNotIn("abc123", str(issue))
        self.assertEqual(form_decision(Mock(action="decline"), key), ("decline", None))
        ok = Mock(action="accept", data=Decision(suffix="abc123", approve=True))
        self.assertEqual(form_decision(ok, key), ("accept", None))

    def test_pair_prompt_expires_without_a_keystroke(self):
        from henubci_mcp.tasks import approval
        with (
            patch.object(approval.sys, "stdin") as stdin,
            patch.object(approval.sys, "stdout"),
            patch.object(approval.select, "select", return_value=([], [], [])) as wait,
            patch.object(approval.termios, "tcflush") as flush,
            patch.object(approval, "monotonic", return_value=10),
            patch("builtins.input") as read,
        ):
            with self.assertRaises(TimeoutError):
                approval.read_pair_code(130)
            wait.assert_called_once_with([stdin], [], [], 120)
            read.assert_not_called()
            flush.assert_called_once_with(stdin.fileno(), approval.termios.TCIFLUSH)

    def test_only_paired_host_can_answer(self):
        tools = {t.name: t for t in make_server(tasks=True)._tool_manager.list_tools()}
        self.assertEqual(len(tools), 89)
        self.assertFalse(
            set(INTERACTIVE)
            & {t.name for t in make_server()._tool_manager.list_tools()}
        )
        for name in INTERACTIVE:
            t = tools[name]
            self.assertTrue(t.output_schema)
            self.assertTrue(
                set(t.parameters["properties"]) <= ({"file_id"} if name=="request_attachment_cleanup" else {"operation_id","seconds"})
            )
            self.assertIn(
                "error", dispatch(Mock(task_proposals=True), name, {"confirm": True})
            )
        self.assertTrue(tools["request_task_confirmation"].annotations.destructiveHint)
        self.assertFalse(tools["request_attachment_upload"].annotations.readOnlyHint)

    def test_codex_schema_and_strict_response(self):
        for cls in (Pair, Decision):
            self.assertEqual(
                set(cls.model_json_schema()), {"type", "properties", "required"}
            )
        for obj in (
            {"suffix": "123456", "approve": "true"},
            {"approve": True},
            {"suffix": "123456", "approve": True, "ticket": "x"},
        ):
            with self.assertRaises(ValidationError):
                Decision.model_validate(obj)

    def test_terminal_refuses_other_answers(self):
        key = str(uuid4())
        appr = Mock()
        finish = Mock()
        appr.preview.return_value = (
            {
                "operationId": key,
                "preview": {"title": "模拟"},
                "action": "cancel",
                "expiresAt": "模拟",
                "origin": "https://fixture.invalid",
                "memberId": 7,
            },
            finish,
        )
        with (
            patch("builtins.print"),
            patch("builtins.input", return_value="YES"),
            self.assertRaises(Problem),
        ):
            terminal_decision(appr, key)
        finish.assert_not_called()
        with (
            patch("builtins.print"),
            patch("builtins.input", return_value="拒绝 " + key[-6:]),
        ):
            terminal_decision(appr, key, True)
        finish.assert_called_once_with("decline")

    def test_file_selection_limits_and_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.txt"
            p.write_bytes(b"selected")
            snap = File.select(p)
            p.write_bytes(b"changed")
            self.assertEqual(snap.body, b"selected")
            link = p.with_name("link.txt")
            link.symlink_to(p)
            with self.assertRaises(OSError):
                File.select(link)
            with p.open("wb") as f:
                f.truncate(10 * 1024 * 1024 + 1)
            with self.assertRaises(Problem):
                File.select(p)
            p.write_bytes(b"")
            with self.assertRaises(Problem):
                File.select(p)
            with self.assertRaises(Problem):
                File.select(p.with_suffix(".exe"))
            p.write_bytes(b"selected")
            appr = Mock()
            with (
                patch("builtins.print"),
                patch("builtins.input", return_value=""),
                self.assertRaises(Problem),
            ):
                terminal_upload(appr, p)
            appr.upload.assert_not_called()

    def test_draft_only_and_explicit_null(self):
        seen = []

        def handler(req):
            self.assertEqual(req.url.path, "/api/mcp/tasks")
            payload = json.loads(req.content)
            seen.append(payload["input"])
            return httpx.Response(
                200, json={"data": {"operationId": payload["id"], "state": "pending"}}
            )

        with httpx.Client(
            base_url="https://fixture.invalid", transport=httpx.MockTransport(handler)
        ) as client:
            q = Queries(client, 1)
            q.task_proposals = True
            for tool, kw in (
                ("edit_task", dict(title="更新")),
                ("change_deadline", dict(deadline=None)),
                ("set_capacity", dict(capacity=None)),
                ("change_delivery", dict(delivery="shared")),
                ("claim_task", {}),
                ("cancel_task", {}),
                ("close_claims", {}),
            ):
                self.assertIn(
                    "data", dispatch(q, "prepare_" + tool, dict(task_id=1, **kw))
                )
            for tool, kw in (
                ("edit_task", {}),
                ("change_deadline", {}),
                ("set_capacity", dict(capacity=True)),
                ("change_deadline", dict(deadline="2027-03-04")),
                ("change_delivery", dict(delivery="other")),
                ("claim_task", dict(member_id=9)),
                ("cancel_task", dict(confirm=True)),
                ("close_claims", dict(ticket="x")),
            ):
                self.assertIn(
                    "error", dispatch(q, "prepare_" + tool, dict(task_id=1, **kw))
                )
        self.assertEqual(
            [v["action"] for v in seen],
            ["edit", "deadline", "capacity", "delivery", "claim", "cancel", "close"],
        )
        self.assertIsNone(seen[1]["deadline"])
        self.assertIsNone(seen[2]["capacity"])

    def test_diagnostics_and_control_characters(self):
        self.assertIn("超时", explain_failure(httpx.ReadTimeout("sensitive")))
        self.assertNotIn("sensitive", explain_failure(httpx.ConnectError("sensitive")))
        for c in ("\x1b", "\u202e", "\u2066", "\u200b"):
            self.assertNotIn(c, visible({"title": "标题" + c}))

    def test_wait_only_reads_receipt(self):
        call = Mock(return_value={"data": {"state": "pending"}})
        result = wait_result(call, "key", 0)
        self.assertEqual(result["state"], "pending")
        self.assertTrue(result["waitTimedOut"])
        self.assertNotIn("waitTimedOut", call.return_value["data"])
        call.assert_called_once_with("get_operation_status", {"operation_id": "key"})

    def test_cli_flags(self):
        self.assertIsNone(parse(["deadline", "2", "--no-deadline"])[1]["deadline"])
        self.assertIsNone(parse(["capacity", "2", "--unlimited"])[1]["capacity"])
        self.assertEqual(
            parse(["submit", "2", "--file", "报告.pdf"])[1]["file"], ["报告.pdf"]
        )
        with patch("sys.stderr"), self.assertRaises(SystemExit):
            parse(["decide", str(uuid4()), "--yes"])
