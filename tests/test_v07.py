import json
import unittest
from uuid import uuid4

import httpx
from henubci import parse
from henubci_mcp.tasks.operations import TASK_TOOLS
from server import make_server
from service import Queries, dispatch


class TestOperations(unittest.TestCase):
    def setUp(self):
        self.requests = []

        def handler(req):
            body = json.loads(req.content)
            self.requests.append(body)
            self.assertEqual((req.method, req.url.path), ("POST", "/api/mcp/tasks"))
            if body["method"] == "prepare":
                return httpx.Response(
                    200, json={"data": {"operationId": body["id"], "state": "pending"}}
                )
            if body["method"] == "actions":
                return httpx.Response(200, json={"data": getattr(self, "rights", {})})
            return httpx.Response(200, json={"data": {"canCreate": True}})

        self.client = httpx.Client(
            base_url="https://fixture.invalid", transport=httpx.MockTransport(handler)
        )
        self.q = Queries(self.client, 1)
        self.addCleanup(self.client.close)

    def test_default_off(self):
        for name in TASK_TOOLS:
            self.assertIn("error", dispatch(self.q, name, {}))
        self.assertEqual(self.requests, [])
        self.assertEqual(len(make_server()._tool_manager.list_tools()), 45)
        with self.assertRaises(ValueError):
            make_server(True, True)

    def test_discovery(self):
        tools = make_server(tasks=True)._tool_manager.list_tools()
        self.assertEqual(len(tools), 89)
        self.assertTrue(set(TASK_TOOLS) <= set(t.name for t in tools))
        for t in tools:
            self.assertFalse(t.name.startswith(("confirm", "execute", "delete")))
            if t.name.startswith("prepare_"):
                self.assertFalse(t.annotations.readOnlyHint)
                self.assertNotIn("confirm", t.parameters["properties"])

    def test_forged_input_and_paths(self):
        self.q.task_proposals = True
        for name, args in [
            ("prepare_complete_task", dict(task_id=12, confirm=True)),
            ("prepare_complete_task", dict(task_id=True)),
            ("prepare_submit_result", dict(task_id=1, file_ids=["/etc/passwd"])),
            ("prepare_attachment_upload", dict(path="sample.pdf")),
            ("get_operation_status", dict(operation_id="../confirm")),
            (
                "prepare_create_task",
                dict(title="X", description="Y", member_ids=[2], deadline="2026-01-02"),
            ),
            ("confirm_operation", {}),
        ]:
            self.assertIn("error", dispatch(self.q, name, args))
        self.assertFalse(self.requests)

    def test_payload(self):
        self.q.task_proposals = True
        key = str(uuid4())
        out = dispatch(
            self.q,
            "prepare_create_task",
            dict(
                title="测试",
                description="说明",
                member_ids=[2],
                assignments=[{"member_id": 2, "description": "分析"}],
                request_id=key,
            ),
        )
        self.assertEqual(
            out["data"]["confirmationUrl"], "https://fixture.invalid/mcp/confirm/" + key
        )
        self.assertIn("📝 待确认", out["data"]["chatConfirmation"])
        self.assertIn("✅ 确认执行", out["data"]["chatConfirmation"])
        self.assertIn(key[-6:], out["data"]["chatConfirmation"])
        self.assertEqual(
            self.requests[0]["input"]["task"]["personalAssignments"],
            [dict(studentId=2, description="分析")],
        )
        self.assertNotIn("actor", self.requests[0])
        self.assertEqual(
            dispatch(self.q, "prepare_attachment_upload", {})["data"]["uploadUrl"],
            "https://fixture.invalid/mcp/files",
        )

    def test_timeout_no_retry(self):
        self.q.task_proposals = True
        attempts = []

        def timeout(req):
            attempts.append(req)
            raise httpx.ReadTimeout("test")

        with httpx.Client(
            base_url="https://fixture.invalid", transport=httpx.MockTransport(timeout)
        ) as c:
            self.q.client = c
            key = str(uuid4())
            err = dispatch(
                self.q, "prepare_complete_task", dict(task_id=1, request_id=key)
            )
            self.assertIn(key, err["error"])
            self.assertEqual(len(attempts), 1)

    def test_chat_decision_hands_off_to_independent_channel(self):
        self.q.task_proposals = True
        key = str(uuid4())
        state = "pending"
        response_id = key
        preview = {"task": {"title": "测\n试\u202e[链接](abc)", "description": "模拟公告",
                            "kind": "announcement", "deadline": None},
                   "members": [], "files": [], "notifyCount": 0}
        calls = []

        def handler(req):
            self.assertEqual((req.method, req.url.path), ("POST", "/api/mcp/tasks"))
            body = json.loads(req.content)
            calls.append(body)
            data = {"operationId": response_id, "state": state, "action": "create",
                    "expiresAt": "2026-12-22T07:19:26.062Z"}
            if body["method"] == "preview" and state == "pending":
                data["preview"] = preview
            return httpx.Response(200, json={"data": data})

        self.q.client = self.enterContext(httpx.Client(
            base_url="https://fixture.invalid", transport=httpx.MockTransport(handler)))

        def decide(choice):
            calls.clear()
            cmd, args = parse(["chat-decide", key, choice])
            self.assertEqual(cmd, "chat-decide")
            self.assertFalse(args.pop("json"))
            out = dispatch(self.q, "decide_operation_in_chat", args)
            method = "status" if choice == "cancel" else "preview"
            self.assertEqual(calls, [{"method": method, "id": key}])
            return out

        for choice in ("accept", "decline"):
            data = decide(choice)["data"]
            self.assertEqual(data["state"], "pending")
            self.assertEqual(data["chatDecision"], choice)
            self.assertTrue(data["requiresIndependentConfirmation"])
            self.assertEqual(data["confirmationUrl"], "https://fixture.invalid/mcp/confirm/" + key)
            self.assertNotIn("ticket", data)
            summary = data["chatConfirmation"]
            for part in ("公告", "测 试", "模拟公告", "预计通知 0 人", "15:19:26 北京时间"):
                self.assertIn(part, summary)
            self.assertNotIn("[链接](abc)", summary)
            self.assertNotIn("\u202e", summary)
        held = decide("cancel")["data"]
        self.assertEqual(held["state"], "pending")
        self.assertNotIn("confirmationUrl", held)
        self.assertNotIn("chatConfirmation", held)
        preview = None
        self.assertIn("error", decide("accept"))
        for state in ("expired", "done", "declined"):
            for choice in ("accept", "decline", "cancel"):
                result = decide(choice)["data"]
                self.assertEqual(result["state"], state)
                self.assertNotIn("confirmationUrl", result)
                self.assertNotIn("chatDecision", result)
        state = "unknown"
        self.assertIn("error", decide("accept"))
        state, response_id = "done", str(uuid4())
        self.assertIn("error", decide("cancel"))

    def test_workflow_summary_shows_new_roster_and_each_step(self):
        from henubci_mcp.tasks.summary import pending_summary
        summary = pending_summary({
            "operationId": str(uuid4()), "action": "workflow", "preview": {"steps": [
                {"action": "assign", "title": "组会", "members": [{"name": "原成员"}],
                 "after": {"members": [{"name": "新成员"}]}, "added": [2], "removed": [1]},
                {"action": "deadline", "after": {"deadline": "2026-12-22T15:00:00Z"}},
            ]}
        })
        for part in ("1. 替换名单", "组会", "新成员", "移除成员 1", "2. 调整截止时间", "23:00:00 北京时间"):
            self.assertIn(part, summary)
        self.assertNotIn("原成员", summary)

    def test_old_bridge_only_receives_read_requests(self):
        from unittest.mock import patch
        from server import call_local

        key = str(uuid4())
        for choice in ("accept", "decline", "cancel"):
            info = {"operationId": key, "state": "pending", "action": "create",
                    "chatConfirmation": "old", "preview": {"task": {"title": "模拟标题"}},
                    "confirmationUrl": "https://fixture.invalid/mcp/confirm/" + key}
            with patch("server._call_bridge", return_value={"data": info}) as bridge:
                result = call_local("decide_operation_in_chat", {"operation_id": key, "decision": choice})["data"]
                bridge.assert_called_once_with(
                    "get_operation_status" if choice == "cancel" else "get_operation_preview",
                    {"operation_id": key})
                if choice == "cancel":
                    self.assertNotIn("confirmationUrl", result)
                else:
                    self.assertIn("模拟标题", result["chatConfirmation"])
                    self.assertTrue(result["requiresIndependentConfirmation"])
        with patch("server._call_bridge", return_value={"data": {"operationId": str(uuid4()), "state": "done"}}):
            self.assertIn("error", call_local("decide_operation_in_chat", {"operation_id": key, "decision": "accept"}))

    def test_lost_bridge_reply(self):
        from unittest.mock import patch
        from server import call_local

        with patch("server.socket.socket") as sock:
            stream = sock.return_value.__enter__.return_value
            stream.makefile.return_value.__enter__.return_value.readline.side_effect = (
                TimeoutError
            )
            for key in [None, str(uuid4())]:
                result = call_local(
                    "prepare_complete_task", dict(task_id=1, request_id=key)
                )
                sent = json.loads(stream.sendall.call_args.args[0])["args"][
                    "request_id"
                ]
                self.assertTrue(sent)
                if key:
                    self.assertEqual(sent, key)
                self.assertIn(sent, result["error"])
            self.assertEqual(stream.sendall.call_count, 2)

    def test_diagnostics(self):
        from unittest.mock import patch
        from service import diagnostics

        with patch.object(self.q, "get_my_dashboard", return_value={}):
            for enabled in [False, True]:
                self.q.task_proposals = enabled
                status = self.q.get_connection_status()
                self.assertEqual(status["taskProposals"], enabled)
                self.assertEqual(
                    bool(diagnostics(status, 89, True)["advice"]), not enabled
                )

    def test_reopen(self):
        self.q.task_proposals = True
        op = "prepare_reopen_task"
        key = str(uuid4())
        args = dict(task_id=7, deadline=None, request_id=key)
        for self.rights in [{}, {"canReopen": False}]:
            self.assertIn("error", dispatch(self.q, op, args))
        self.assertEqual([r["method"] for r in self.requests], ["actions", "actions"])
        self.rights = {"canReopen": True}
        self.assertEqual(dispatch(self.q, op, args)["data"]["state"], "pending")
        self.assertEqual(self.requests[-1], dict(method="prepare", id=key, input=dict(
            action="reopen", taskId=7, deadline=None, claimsOpen=False)))
        self.requests.clear()
        for invalid in [dict(task_id=7), dict(args, deadline="2027-03-01"),
                        dict(args, claims_open="true"), dict(args, confirm=True)]:
            self.assertIn("error", dispatch(self.q, op, invalid))
        self.assertEqual(self.requests, [])

    def test_reopen_cli(self):
        from unittest.mock import patch
        from henubci import main
        with patch("henubci.call_local", return_value={"data": {}}) as call, patch("builtins.print"):
            main(["reopen", "7", "--no-deadline"])
            call.assert_called_once_with("prepare_reopen_task", dict(
                task_id=7, deadline=None, claims_open=False))
            main(["reopen", "7", "--deadline", "2027-03-01 18:00", "--claims-open"])
            self.assertEqual(call.call_args.args[1], dict(
                task_id=7, deadline="2027-03-01T18:00:00+08:00", claims_open=True))

    def test_terminal(self):
        cmd, args = parse(
            ["assign", "1", "--members", "2", "3", "--groups", "--assignment", "2=分析"]
        )
        self.assertEqual(
            (cmd, args["member_ids"], args["group_ids"]), ("assign", [2, 3], [])
        )
        self.assertEqual(args["assignments"][0], dict(member_id=2, description="分析"))
        _, args = parse(
            [
                "create",
                "--members",
                "2",
                "--title",
                "测试",
                "--description",
                "说明",
                "--deadline",
                "明天 18:00",
            ]
        )
        self.assertTrue(args["deadline"].endswith("18:00:00+08:00"))


class TestProtocol(unittest.IsolatedAsyncioTestCase):
    async def test_nested_assignments_reach_bridge_as_json(self):
        from unittest.mock import patch

        args = dict(
            title="测试",
            description="内容",
            member_ids=[2],
            assignments=[dict(member_id=2, description="分工")],
        )
        with patch(
            "server.call_local", return_value={"data": {"state": "pending"}}
        ) as call:
            await make_server(tasks=True).call_tool("prepare_create_task", args)
        self.assertEqual(
            json.loads(json.dumps(call.call_args.args[1]))["assignments"],
            args["assignments"],
        )
