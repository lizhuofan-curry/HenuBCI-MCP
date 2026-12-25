"""Isolated login bridge and delegated action regression tests."""
import json
import time
import unittest
from types import SimpleNamespace
from uuid import uuid4

import httpx
from henubci_mcp.tasks.operations import Problem, chat_decision, operation, prepare


class DelegationTests(unittest.TestCase):
    def setUp(self):
        self.key = str(uuid4())
        self.headers_seen = []
        self.proof = "b" * 64
        self.client = self.enterContext(httpx.Client(base_url="https://fixture.invalid",
                                         transport=httpx.MockTransport(self.respond)))
        self.q = SimpleNamespace(client=self.client, chat_grant=f"{int(time.time()*1000)+30000}."+"a"*64,
                                 chat_client="c"*32, chat_tickets={})
        self.drop = False
        self.state = "pending"

    def respond(self, request):
        payload = json.loads(request.content)
        self.assertEqual(payload["id"], self.key)
        self.headers_seen.append(request.headers.get("x-henubci-chat-client"))
        data = dict(operationId=self.key, state=self.state, action="create")
        if request.url.path == "/api/mcp/chat":
            self.assertEqual(request.headers["x-henubci-chat-grant"], self.q.chat_grant)
            self.assertEqual(request.headers["x-henubci-chat-client"], "c"*32)
            self.assertEqual(payload, dict(choice="accept", proof=self.proof, id=self.key))
            self.state = "done"
            if self.drop:
                raise httpx.ReadTimeout("fixture")
            data.update(state=self.state, result={"channel":"chat", "taskId":3})
        else:
            self.assertEqual(request.url.path, "/api/mcp/tasks")
            if payload["method"] == "prepare":
                data.update(chatTicket=self.proof, chatExpiresAt="2026-12-22T08:00:00Z")
            if payload["method"] in ("prepare", "preview"):
                data["preview"] = {
                    "task":{"description":"文"*200+"末尾", "title":"模拟", "delivery":"shared",
                            "personalAssignments":[{"studentId":7, "description":"复核"}]},
                    "members":[dict(name=f"模拟{i}", id=i) for i in range(1,8)],
                    "files":[dict(name="附件.pdf", size=1024)], "groups":{"1":"一组"}, "notifyCount":8,
                }
        return httpx.Response(200, json={"data":data})

    def draft(self):
        return prepare(self.q, self.key, action="create")

    def test_full_summary_and_hidden_proof(self):
        result = self.draft()
        self.assertTrue(result["chatExecution"])
        self.assertNotIn("confirmationUrl", result)
        for secret in (self.proof, self.q.chat_grant):
            self.assertNotIn(secret, str(result))
        for field in ("末尾", "一组", "模拟7", "复核", "附件.pdf", "共同提交", "立即发布"):
            self.assertIn(field, result["chatConfirmation"])
        status = operation(self.q,"status",self.key)
        self.assertNotIn("立即发布", status["chatConfirmation"])
        self.assertEqual(chat_decision(self.q,self.key,"accept")["state"], "done")

    def test_cancel_and_other_client_cannot_write(self):
        self.draft()
        self.assertEqual(chat_decision(self.q,self.key,"cancel")["state"], "pending")
        self.q.chat_client = "d"*32
        other = chat_decision(self.q,self.key,"accept")
        self.assertTrue(other["requiresIndependentConfirmation"])
        self.assertNotIn("chatExecution", other)
        self.assertEqual(self.headers_seen, ["c"*32, None, None])

    def test_expired_grant_cannot_submit(self):
        self.draft()
        self.q.chat_grant = "1000000000000."+"a"*64
        self.assertEqual(chat_decision(self.q,self.key,"accept")["state"], "pending")
        self.assertEqual(self.headers_seen, ["c"*32, None])

    def test_lost_reply_no_replay(self):
        self.draft()
        self.drop = True
        with self.assertRaisesRegex(Problem, self.key):
            chat_decision(self.q,self.key,"accept")
        self.assertEqual(operation(self.q,"status",self.key)["state"], "done")
        self.assertEqual(self.headers_seen, ["c"*32,"c"*32,None])
