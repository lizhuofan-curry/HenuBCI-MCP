"""Synthetic website only. No user credentials, model or local file access."""
import json
import unittest
from unittest.mock import patch

import httpx
from mcp.shared.memory import create_connected_server_and_client_session

from henubci_mcp.queries.library import LIBRARY
from service import Queries, dispatch
from server import make_server


A = "47f6f9ac-c7b1-4712-b2c1-3cc28f169ea6"
B = "06180d46-7a42-4fc8-a946-cb05490df420"


class Library(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.calls = []

        def site(req):
            self.assertEqual((req.method, req.url.path), ("POST", "/api/mcp/knowledge"))
            payload = json.loads(req.content)
            self.calls.append(payload)
            return httpx.Response(200, json={"data": {
                "documents": [{"id": A, "title": "样例.md", "storageKey": "private-marker"}],
                "hits": [{"file": A, "location": "第 1 行", "text": "材料费 35 元",
                          "locator": {"kind": "text-line", "value": "1", "path": "private-marker"}}],
                "token": "private-marker",
            }})

        client = self.enterContext(httpx.Client(base_url="https://lab.test", transport=httpx.MockTransport(site)))
        self.q = Queries(client, 1)

    def test_library_login_does_not_request_member_directory(self):
        from connect import login
        paths = []
        def site(req):
            paths.append(req.url.path)
            if req.method == "POST":
                self.assertNotIn("x-henubci-delegate", req.headers)
                return httpx.Response(200, headers={"Set-Cookie":"test=session"})
            return httpx.Response(200, json={"data":{"memberId":2}})
        with httpx.Client(base_url="https://lab.test", transport=httpx.MockTransport(site)) as client:
            q = login(client, "fixture", "fixture", library=True)
            self.assertTrue(q.library_read)
            self.assertEqual(paths, ["/api/auth/sign-in/username", "/api/my/workbench"])

    async def test_only_explicit_library_session(self):
        self.assertIn("error", dispatch(self.q, "list_knowledge_documents", {}))
        self.assertFalse(set(LIBRARY) & {t.name for t in await make_server().list_tools()})
        self.q.library_read = True
        for name, args in [
            ("list_tasks", {}), ("prepare_create_task", {}),
            ("list_knowledge_documents", {"scope": "all"}),
            ("list_knowledge_documents", {"offset": True}),
            ("ask_knowledge_document", {"file": A, "question": "要求", "index": "rebuild"}),
            ("compare_knowledge_documents", {"files": [A, A], "question": "要求"}),
            ("search_knowledge_documents", {"files": ["../private"], "question": "要求"}),
        ]:
            self.assertIn("error", dispatch(self.q, name, args))
        self.assertFalse(self.calls)

    async def test_mcp_protocol_and_request_mapping(self):
        self.q.library_read = True
        cases = [
            ("list_knowledge_documents", "list", {"scope": "shared", "offset": 0}),
            ("search_knowledge_documents", "search", {"files": [A], "question": "材料费"}),
            ("compare_knowledge_documents", "compare", {"files": [B, A], "question": "对比材料费"}),
            ("verify_knowledge_citation", "citation", {"file": A, "location": "第 1 行", "quote": "材料费 35 元"}),
            ("ask_knowledge_document", "ask", {"file": A, "question": "材料费是多少"}),
        ]
        svc = make_server(profile="library")
        with patch("server.call_local", side_effect=lambda name, args: dispatch(self.q, name, args)):
            async with create_connected_server_and_client_session(svc) as session:
                tools = (await session.list_tools()).tools
                self.assertEqual({t.name for t in tools}, set(LIBRARY))
                self.assertTrue(all(t.annotations.readOnlyHint for t in tools))
                for name, method, args in cases:
                    result = await session.call_tool(name, args)
                    self.assertFalse(result.isError, result)
                    self.assertNotIn("private-marker", str(result))
                    payload = result.structuredContent["result"]
                    if method == "list":
                        self.assertEqual(payload, {"documents": [{"id": A, "title": "样例.md"}]})
                    else:
                        self.assertEqual(payload["hits"][0]["locator"]["value"], "1")
                    self.assertEqual(self.calls[-1], dict(args, method=method))
