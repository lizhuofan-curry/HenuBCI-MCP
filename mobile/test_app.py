import unittest

import httpx
from starlette.testclient import TestClient

from mobile.app import SESSION, TOOL, WORKBENCH, create

ORIGIN = "https://lab.test"
HEADERS = {"origin": ORIGIN, "accept": "application/json, text/event-stream",
           "cookie": "other=private; " + SESSION + "=one", "MCP-Protocol-Version": "2025-11-25"}


class MobileTests(unittest.TestCase):
    def setUp(self):
        self.seen = []
        self.status = 200
        self.client = self.enterContext(TestClient(
            create("lab.test", httpx.MockTransport(self.site)), base_url=ORIGIN))

    def site(self, request):
        self.seen.append(request)
        self.assertEqual(str(request.url).split("?")[0], WORKBENCH)
        self.assertEqual(request.method, "GET")
        self.assertNotIn("other", request.headers["cookie"])
        self.assertNotIn("authorization", request.headers)
        title = "A" if request.headers["cookie"] == SESSION + "=one" else "B"
        start = int(request.url.params.get("offset", "0"))
        rows = [dict(id=i+1, round_id=1, deadline=None, title=title, late=None,
                     status="returned", author_name="secret") for i in range(start, min(21, start+20))]
        if self.status == 204:
            return httpx.Response(200, json={"data": {"todo": 21, "rows": []}})
        return httpx.Response(self.status, json={"data": dict(todo=21, due=0, review=0, rows=rows)})

    def rpc(self, method, params, **headers):
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        if method != "notifications/initialized":
            msg["id"] = 1
        return self.client.post("/mcp", headers=HEADERS | headers, json=msg)

    def call(self, **args):
        return self.rpc("tools/call", {"name": TOOL, "arguments": args})

    def test_browser_sequence(self):
        page = self.client.get("/my-tasks")
        self.assertIn("/login?next=%2Fmy-tasks", page.text)
        self.assertIn("script-src 'sha256-", page.headers["content-security-policy"])
        self.assertIn("no-store", page.headers["cache-control"])
        self.assertFalse(self.seen)
        r = self.rpc("initialize", dict(protocolVersion="2025-11-25", capabilities={},
                                      clientInfo=dict(name="browser", version="1")))
        self.assertEqual(r.json()["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual(self.rpc("notifications/initialized", {}).status_code, 202)
        tool, = self.rpc("tools/list", {}).json()["result"]["tools"]
        self.assertEqual(tool["name"], TOOL)
        self.assertTrue(tool["annotations"]["readOnlyHint"])
        self.assertEqual(set(tool["inputSchema"]["properties"]), {"section", "offset"})

    def test_pages_and_member_isolation(self):
        first = self.call(section="todo")
        self.assertNotIn("secret", first.text)
        self.assertIn("no-store", first.headers["cache-control"])
        data = first.json()["result"]["structuredContent"]
        self.assertEqual(data["nextOffset"], 20)
        self.assertEqual(data["tasks"][0]["title"], "A")
        last = self.rpc("tools/call", {"name": TOOL, "arguments": {"offset": 20}},
                        cookie=SESSION + "=two").json()["result"]["structuredContent"]
        self.assertEqual(len(last["tasks"]), 1)
        self.assertIsNone(last["nextOffset"])
        self.assertEqual(last["tasks"][0]["title"], "B")
        self.assertEqual(self.seen[-1].headers["cookie"], SESSION + "=two")

    def test_reject_before_upstream(self):
        for args in ({"section": "courses"}, {"member": 3}, {"offset": True}, {"offset": -1}):
            self.assertEqual(self.call(**args).status_code, 400)
        for headers, status in [({"origin": "https://other.test"}, 403), ({"host": "other.test"}, 403),
                                ({"cookie": ""}, 401), ({"cookie": (SESSION + "=x; ")*2}, 401),
                                ({"authorization": "Bearer fake"}, 403), ({"sec-fetch-site": "cross-site"}, 403)]:
            self.assertEqual(self.rpc("tools/list", {}, **headers).status_code, status)
        self.assertEqual(self.rpc("tools/call", {"name": "write"}).status_code, 400)
        self.assertEqual(self.client.get("/mcp").status_code, 405)
        self.assertEqual(self.client.post("/mcp?token=x").status_code, 404)
        self.assertEqual(self.rpc("initialize", {"text": "x"*17000}).status_code, 413)
        self.assertFalse(self.seen)

    def test_recheck_and_fail_closed(self):
        self.assertEqual(self.call().status_code, 200)
        for self.status, expected in [(401, 401), (403, 403), (302, 502), (500, 502), (204, 502)]:
            response = self.call()
            self.assertEqual(response.status_code, expected)
            self.assertFalse(response.content)
