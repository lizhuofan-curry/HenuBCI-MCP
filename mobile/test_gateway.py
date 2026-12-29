"""Only simulated members. Browser decisions below never run against a network origin."""
import asyncio
from contextlib import asynccontextmanager
import base64
import hashlib
import re
import secrets
import time
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from starlette.testclient import TestClient

from henubci_mcp.portable import authorized, endpoint, proxy
from mcp.shared.memory import create_connected_server_and_client_session
from . import test_claude
from .app import SESSION
from .claude import create
from .gateway import AUTH, RESOURCE, MultiProvider, DraftProvider, BOTH, READ, ALL, WORKSPACE

ORIGIN = test_claude.ORIGIN
URL = ORIGIN + RESOURCE
TARGET = "http://127.0.0.1:55117/callback"
BROWSER = {"origin": ORIGIN}


class Gateway(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.active = True
        self.app = create("lab.test", httpx.MockTransport(self.site), provider=DraftProvider)
        self.c = self.enterContext(TestClient(self.app, base_url=ORIGIN))

    def site(self, req):
        if req.url.params.get("section") == "courses":
            return httpx.Response(200, json={"data": {"day": "2026-01-01", "courses": 1, "rows": [
                dict(title="模拟课", location="教室", start="08:00", finish="08:45", teacher="hidden-teacher-marker")]}})
        return test_claude.ConnectorTests.site(self, req)

    def register(self, target=TARGET):
        return self.c.post(AUTH + "/register", json={"redirect_uris": [target]})

    def issue(self, choice="read", scopes=BOTH, target=TARGET, pinned=None, logout=False, minutes=None, **changes):
        cid = pinned or self.register(target).json()["client_id"]
        verifier = secrets.token_urlsafe(48)
        query = dict(client_id=cid, redirect_uri=target, response_type="code", resource=URL,
                     scope=scopes, state="state", code_challenge_method="S256",
                     code_challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode())
        self.c.cookies.set(SESSION, "fixture")
        page = self.c.get(AUTH + "/authorize", params=query)
        self.assertEqual(page.headers["referrer-policy"], "same-origin")
        self.assertIn("A&lt;test&gt;", page.text)
        form = {"csrf": re.search('name="csrf" value="([^"]+)', page.text)[1], "choice": choice}
        if minutes is not None:
            form["minutes"]=minutes
        self.assertEqual(self.c.post(AUTH + "/consent", data=form).status_code, 403)
        self.assertEqual(self.c.post(AUTH + "/consent", data=form, headers={"origin": "null"}).status_code, 403)
        r = self.c.post(AUTH + "/consent", data=form, headers=BROWSER, follow_redirects=False)
        self.c.cookies.clear()
        if (choice == "draft" and scopes == READ) or (choice == "full" and scopes != ALL):
            self.assertEqual(r.status_code, 400)
            return
        self.assertEqual(r.status_code, 303)
        params = parse_qs(urlsplit(r.headers["location"]).query)
        if choice == "deny":
            self.assertNotIn("code", params)
            return
        data = dict(grant_type="authorization_code", resource=URL, code=params["code"][0],
                    redirect_uri=target, code_verifier=verifier, client_id=cid)
        if logout:
            self.active = False
        r = self.c.post(AUTH + "/token", data=data | changes)
        if changes or logout:
            self.assertGreaterEqual(r.status_code, 400)
            return
        self.assertEqual(r.status_code, 200, r.text[:50] if r.status_code != 200 else "")
        self.assertNotEqual(self.c.post(AUTH + "/token", data=data).status_code, 200)
        return cid, r.json()

    def rpc(self, token, name=None, **args):
        payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        if name:
            payload.update(method="tools/call", params=dict(name=name, arguments=args))
        return self.c.post(RESOURCE, json=payload, headers={
            "authorization": "Bearer " + token["access_token"], "accept": "application/json, text/event-stream"})

    def test_local_handoff_explains_client_callback_without_changing_destination(self):
        from .oauth_views import consent
        for target in (TARGET, "http://localhost:55117/callback", "http://[::1]:55117/callback",
                       "https://chatgpt.com/connector_platform_oauth_redirect"):
            with self.subTest(target=target):
                page = consent("<fixture>", "abc", "<client>", target, {"read"}, False)
                html = page.body.decode()
                policy = page.headers["content-security-policy"]
                self.assertIn(f"form-action 'self' {target}", policy)
                self.assertIn("default-src 'none'", policy)
                self.assertNotIn("<script", html)
                self.assertNotIn(f'href="{target}"', html)
                self.assertIn("&lt;client&gt;", html)
                self.assertIn("&lt;fixture&gt;", html)
                self.assertEqual("Authentication complete" in html, target.startswith("http://"))
                self.assertEqual("本机回调地址" in html, target.startswith("http://"))

    def test_management_counts_only_current_authorizations(self):
        path = AUTH + "/manage"
        self.c.cookies.set(SESSION, "fixture")
        empty = self.c.get(path).text
        self.assertIn('href="/ai-connect"', empty)
        self.assertIn("尚未到期的授权 · 0", empty)
        self.assertIn("暂无授权", empty)
        self.assertIn("暂无调用记录", empty)
        self.issue(minutes="15")
        self.c.cookies.set(SESSION, "fixture")
        granted = self.c.get(path).text
        self.assertIn("尚未到期的授权 · 1", granted)
        self.assertNotIn("暂无授权", granted)
        self.assertNotIn("连接成功", granted)
        self.assertIn("在线状态请在客户端查看", granted)
        with patch("time.time", return_value=time.time() + 901):
            self.assertIn("尚未到期的授权 · 0", self.c.get(path).text)

    def test_read_only_profile_limits_discovery_consent_and_pat(self):
        app = create("lab.test", httpx.MockTransport(self.site), provider=MultiProvider)
        with TestClient(app, base_url=ORIGIN) as client, patch.object(self, "c", client):
            for path in ("/.well-known/oauth-protected-resource" + RESOURCE,
                         "/.well-known/oauth-authorization-server" + AUTH):
                self.assertEqual(client.get(path).json()["scopes_supported"], WORKSPACE.split())
            self.assertNotIn("prepare", client.get(RESOURCE).headers["www-authenticate"])
            registration = self.register().json()
            self.assertEqual(registration["scope"], WORKSPACE)
            query = dict(client_id=registration["client_id"], redirect_uri=TARGET,
                         response_type="code", resource=URL, state="example", scope=ALL,
                         code_challenge_method="S256", code_challenge="a" * 43)
            denied = client.get(AUTH + "/authorize", params=query)
            self.assertEqual(denied.json()["error"], "invalid_scope")
            self.issue("full", WORKSPACE)
            for choice, count in [("read", 2), ("workspace", 32)]:
                _, token = self.issue(choice, WORKSPACE)
                listing = self.rpc(token).json()["result"]["tools"]
                self.assertEqual(len(listing), count)
                self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in listing))
                self.assertTrue(self.rpc(token, "prepare_task").json()["result"]["isError"])
            client.cookies.set(SESSION, "fixture")
            page = client.get(AUTH + "/manage")
            self.assertNotIn('value="draft"', page.text)
            self.assertNotIn('value="full"', page.text)
            csrf = re.search('name="csrf" value="([^"]+)', page.text)[1]
            res = client.post(AUTH + "/manage", headers=BROWSER,
                              data=dict(csrf=csrf, level="full", minutes="60", create_pat="yes"))
            self.assertEqual(res.status_code, 400)
            self.assertNotIn("/api/mcp/tasks", self.calls)

    def test_dsh_read_header_restricts_chat_grant_for_each_request(self):
        from .gateway import ChatProvider
        from henubci_mcp.remote_catalog import BASIC, CHAT_TOOLS, QUERIES

        with patch.dict("os.environ", MCP_REMOTE_CHAT_SECRET="a" * 64):
            app = create("lab.test", httpx.MockTransport(self.site), provider=ChatProvider)
        with TestClient(app, base_url=ORIGIN) as client, patch.object(self, "c", client):
            client.cookies.set(SESSION, "fixture")
            manage = AUTH + "/manage"
            csrf = re.search('name="csrf" value="([^"]+)', client.get(manage).text)[1]
            page = client.post(manage, headers=BROWSER, data=dict(
                csrf=csrf, create_pat="yes", level="chat", minutes="15",
            ))
            token = {"access_token": re.search("<code>([^<]+)", page.text)[1]}

            def names():
                return {t["name"] for t in self.rpc(token).json()["result"]["tools"]}

            self.assertEqual(names(), BASIC | QUERIES | CHAT_TOOLS)
            client.headers["x-henubci-access"] = "read"
            self.assertEqual(names(), BASIC | QUERIES)
            self.assertIn("模拟课", self.rpc(token, "get_today_courses").text)
            for name in CHAT_TOOLS:
                self.assertTrue(self.rpc(token, name).json()["result"]["isError"])
            self.assertNotIn("/api/mcp/tasks", self.calls)
            self.assertNotIn("/api/mcp/remote-grant", self.calls)
            client.headers["x-henubci-access"] = "write"
            self.assertEqual(self.rpc(token).status_code, 403)
            del client.headers["x-henubci-access"]
            self.assertEqual(names(), BASIC | QUERIES | CHAT_TOOLS)

    def test_revoke_during_read_does_not_disclose_response(self):
        class Captured(MultiProvider):
            def __init__(provider, origin):
                super().__init__(origin)
                self.provider = provider

        def upstream(req):
            response = self.site(req)
            if req.url.params.get("section") == "courses":
                self.provider.grants.clear()
            return response

        app = create("lab.test", httpx.MockTransport(upstream), provider=Captured)
        with TestClient(app, base_url=ORIGIN) as client, patch.object(self, "c", client):
            _, token = self.issue("read", WORKSPACE)
            response = self.rpc(token, "get_today_courses")
            self.assertTrue(response.json()["result"]["isError"])
            self.assertNotIn("模拟课", response.text)
            self.assertEqual(self.rpc(token).status_code, 401)

    def test_registration_budget_recovers(self):
        start = time.monotonic()
        for _ in range(60):
            self.assertEqual(self.register().status_code, 201)
        self.assertEqual(self.register().status_code, 429)
        with patch("mobile.gateway.time.monotonic", return_value=start + 65):
            self.assertEqual(self.register().status_code, 201)

    def test_extended_scopes_are_not_inherited(self):
        from henubci_mcp.remote_catalog import EXTRA, LEGACY_DRAFT, QUERIES, BASIC
        self.issue("full", BOTH)
        self.issue("full", WORKSPACE)
        for mode, expected in (("workspace", QUERIES | BASIC), ("full", BASIC | LEGACY_DRAFT | QUERIES | EXTRA)):
            _, token = self.issue(mode, ALL)
            tools = self.rpc(token).json()["result"]["tools"]
            self.assertEqual({t["name"] for t in tools}, expected)
            for tool in tools:
                self.assertNotIn("request_id", tool["inputSchema"]["properties"])
                if mode == "workspace":
                    self.assertTrue(tool["annotations"]["readOnlyHint"])
            for tool in ("confirm_task", "request_task_confirmation", "list_pending_operations",
                         "get_operation_history", "download_attachment"):
                self.assertTrue(self.rpc(token, tool).json()["result"]["isError"])
            if mode == "workspace":
                self.assertTrue(self.rpc(token, "prepare_complete_task", task_id=1).json()["result"]["isError"])
        self.assertNotIn("/api/mcp/tasks", self.calls)

    def test_short_grant_cannot_refresh_after_limit(self):
        cid, token = self.issue(minutes="15")
        self.assertEqual(self.rpc(token).status_code,200)
        form = dict(grant_type="refresh_token", client_id=cid, resource=URL, refresh_token=token["refresh_token"])
        with patch("time.time",return_value=time.time()+901):
            self.assertGreaterEqual(self.c.post(AUTH+"/token",data=form).status_code,400)
            self.assertEqual(self.rpc(token).status_code,401)

    def test_pat_grants(self):
        self.c.cookies.set(SESSION, "fixture")
        path = AUTH + "/manage"
        def post(**data):
            page = self.c.get(path)
            nonce = re.search('name="csrf" value="([^"]+)',page.text)[1]
            return self.c.post(path,headers=BROWSER,data=dict(csrf=nonce,**data))
        for k,m in [("read","0"), ("draft","481"), ("bogus","60"), ("full","-1")]:
            self.assertEqual(post(create_pat="yes",level=k,minutes=m).status_code,400)
        for k,n in [("read",2), ("draft",5), ("workspace",32), ("full",63)]:
            page=post(create_pat="yes",level=k,minutes="15")
            self.assertIn("no-store",page.headers["cache-control"])
            token={"access_token":re.search("<code>([^<]+)",page.text)[1]}
            self.assertNotIn(token["access_token"],self.c.get(path).text)
            cid=re.search(r"pat:[a-zA-Z0-9_-]{12}",page.text)[0]
            tools=self.rpc(token).json()["result"]["tools"]
            self.assertEqual(len(tools),n)
            for tool in tools:
                for hint in ["readOnlyHint","destructiveHint","idempotentHint"]:
                    self.assertIs(type(tool["annotations"][hint]),bool)
            self.assertTrue(self.rpc(token,"confirm_task").json()["result"]["isError"])
            if k=="read":
                self.assertTrue(self.rpc(token,"prepare_task").json()["result"]["isError"])
            self.assertEqual(post(revoke=cid).status_code,200)
            self.assertEqual(self.rpc(token).status_code,401)
        text=post(create_pat="yes",level="full",minutes="15").text
        token={"access_token":re.search("<code>([^<]+)",text)[1]}
        with patch("time.time",return_value=time.time()+901):
            self.assertEqual(self.rpc(token).status_code,401)

    def test_pat_owner_csrf_and_sign_out(self):
        self.c.cookies.set(SESSION,"fixture")
        path = AUTH + "/manage"
        def csrf():
            return re.search('name="csrf" value="([^"]+)',self.c.get(path).text)[1]
        form = dict(create_pat="yes",minutes="30",level="workspace",csrf=csrf())
        self.assertEqual(self.c.post(path,data=form).status_code,403)
        response=self.c.post(path,headers=BROWSER,data=form)
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.c.post(path,headers=BROWSER,data=form).status_code,403)
        cid=re.search(r"pat:[a-zA-Z0-9_-]{12}",response.text)[0]
        token={"access_token":re.search("<code>([^<]+)",response.text)[1]}
        with patch("mobile.claude.Site.identity",new=AsyncMock(return_value=("other","模拟其他人"))):
            self.assertNotIn(cid,self.c.get(path).text)
            self.assertEqual(self.c.post(path,headers=BROWSER,data=dict(revoke=cid,csrf=csrf())).status_code,400)
        self.assertEqual(self.rpc(token).status_code,200)
        self.active=False
        self.assertEqual(self.rpc(token).status_code,401)
        self.active=True
        self.assertEqual(self.rpc(token).status_code,401)

    def test_personal_device_and_recent_calls_are_private_and_revocable(self):
        self.c.cookies.set(SESSION, "fixture")
        path = AUTH + "/manage"

        def post(**fields):
            page = self.c.get(path)
            csrf = re.search('name="csrf" value="([^"]+)', page.text)[1]
            return self.c.post(path, data=dict(csrf=csrf, **fields), headers=BROWSER)

        create = dict(create_pat="yes", minutes="15", level="read")
        for device in ("x" * 37, "不合法\x00备注"):
            self.assertEqual(post(device=device, **create).status_code, 400)
        page = post(device=" 电脑 <test> ", **create)
        token = {"access_token": re.search("<code>([^<]+)", page.text)[1]}
        cid = re.search(r"pat:[a-zA-Z0-9_-]{12}", page.text)[0]
        self.assertIn("暂无调用记录", self.c.get(path).text)
        self.assertIn("模拟课", self.rpc(token, "get_today_courses").text)
        view = self.c.get(path)
        self.assertIn("no-store", view.headers["cache-control"])
        self.assertIn("电脑 &lt;test&gt;", view.text)
        self.assertIn('title="get_today_courses">今日课表</span><b>成功', view.text)
        for private in ("模拟课", "教室", "hidden-teacher-marker", token["access_token"]):
            self.assertNotIn(private, view.text)
        with patch("mobile.claude.Site.identity", new=AsyncMock(return_value=("other", "模拟其他人"))):
            other = self.c.get(path)
            self.assertIn("暂无调用记录", other.text)
            for private in (cid, "电脑 &lt;test&gt;", "get_today_courses"):
                self.assertNotIn(private, other.text)
        self.assertEqual(post(revoke=cid).status_code, 200)
        self.assertIn("暂无调用记录", self.c.get(path).text)
        self.assertEqual(self.rpc(token).status_code, 401)

    def test_recent_calls_are_limited_across_grants_and_hide_expired_credentials(self):
        first, second = [self.issue(minutes="15")[1] for _ in range(2)]
        self.c.cookies.set(SESSION, "fixture")
        path = AUTH + "/manage"
        for _ in range(7):
            for token in (first, second):
                self.assertFalse(self.rpc(token, "get_today_courses").json()["result"]["isError"])
        self.assertEqual(self.c.get(path).text.count('<span title="get_today_courses">'), 12)
        with patch("time.time", return_value=time.time() + 901):
            view = self.c.get(path).text
            self.assertIn("暂无调用记录", view)
            self.assertNotIn("get_today_courses", view)

    def test_recent_activity_retains_only_known_labels(self):
        from .claude_auth import Grant
        from .tool_catalog import record_call
        from .oauth_views import ACTIVITY, RECENT_LIMIT
        from henubci_mcp.remote_catalog import BASIC, CHAT_TOOLS, QUERIES
        self.assertFalse((BASIC | QUERIES | CHAT_TOOLS) - ACTIVITY.keys())
        grant = Grant("u", "mock", "client", 0)
        record_call(grant, "unknown-client-name", {"state": "caller-supplied"})
        self.assertFalse(grant.recent)
        for _ in range(RECENT_LIMIT + 1):
            record_call(grant, "get_today_courses", {"error": "secret"})
        self.assertEqual(len(grant.recent), RECENT_LIMIT)
        self.assertEqual(grant.recent[-1][2], "失败")
        for fields, expected in [({"chatDecision": "cancel"}, "已暂缓"), ({"timedOut": True}, "等待超时")]:
            record_call(grant, "wait_operation_result", {"state": "pending", **fields})
            self.assertEqual(grant.recent[-1][2], expected)
        self.assertNotIn("secret", repr(grant.recent))

    def test_names_dates_and_no_implicit_commit(self):
        import json
        _, writer = self.issue("full",ALL)
        writes = []
        def fixture(req):
            if req.url.path == "/api/my/workbench":
                return httpx.Response(200,json={"data":dict(memberId=1,todo=0)})
            if req.url.path == "/api/groups":
                return httpx.Response(200,json={"data":[dict(name="算法组",id=12,members=[])]})
            if req.url.path == "/api/mcp/tasks":
                body=json.loads(req.content)
                writes.append(body)
                return httpx.Response(200,json={"data":dict(operationId=body["id"],state="pending")})
            return self.site(req)
        def submit(group,when):
            return self.rpc(writer,"prepare_create_task",title="模拟",description="联测",
                            group_names=[group],deadline=when).json()["result"]["structuredContent"]
        with patch.object(httpx.MockTransport,"handle_async_request",new=self.mock_backend(fixture)):
            self.assertEqual(submit("算法组","下周五晚上")["field"],"deadline")
            self.assertEqual(submit("算法","下周五下午五点")["reason"],"partial")
            self.assertFalse(writes)
            self.assertEqual(submit("算法组","下周五下午五点")["state"],"pending")
            self.assertEqual(len(writes),1)
            self.assertEqual(writes[0]["method"],"prepare")
            self.assertEqual(writes[0]["input"]["task"]["groupIds"],[12])
            self.assertTrue(writes[0]["input"]["task"]["deadline"].endswith("17:00:00+08:00"))

    def test_http_guides(self):
        for scope,count in [("full",5),("workspace",5),("read",1)]:
            _, token=self.issue(scope,ALL)
            def rpc(method, **params):
                r=self.c.post(RESOURCE,json=dict(method=method,id=5,jsonrpc="2.0",params=params),
                    headers={"authorization":"Bearer "+token["access_token"],"accept":"application/json, text/event-stream"})
                return r.json()["result"]
            prompts=rpc("prompts/list")["prompts"]
            self.assertEqual(len(prompts),count)
            for item in prompts:
                self.assertTrue(rpc("prompts/get", name=item["name"])["messages"])
            resources=rpc("resources/list")["resources"]
            self.assertEqual(len(resources),5)
            self.assertIn("henubci://guide/start-here", {r["uri"] for r in resources})
            self.assertIn("text",rpc("resources/read",uri=resources[0]["uri"])["contents"][0])

    def test_knowledge_requires_explicit_temporary_grant(self):
        from .gateway import KNOWLEDGE
        from henubci_mcp.queries.library import LIBRARY
        self.assertNotIn("library", MultiProvider(ORIGIN).choices)
        seen = []

        def fixture(req):
            if req.url.path == "/api/my/workbench":
                return httpx.Response(200, json={"data": {"memberId": 1, "todo": 0}})
            if req.url.path == "/api/mcp/knowledge":
                self.assertNotIn("authorization", req.headers)
                self.assertEqual(req.headers["cookie"], SESSION + "=fixture")
                self.assertEqual(req.headers["origin"], ORIGIN)
                self.assertEqual(req.method, "POST")
                seen.append(req.content)
                return httpx.Response(200, json={"data": {"documents": [{"title":"示例.md","storageKey":"hidden"}]}})
            return self.site(req)

        with patch.dict("os.environ", HENUBCI_KNOWLEDGE_READ="1"):
            self.assertEqual(next(iter(MultiProvider(ORIGIN).choices)), "read")
            app = create("lab.test", httpx.MockTransport(fixture), provider=MultiProvider)
        with TestClient(app, base_url=ORIGIN) as client, patch.object(self, "c", client):
            _, ordinary = self.issue("workspace", WORKSPACE)
            self.assertTrue(self.rpc(ordinary, "list_knowledge_documents").json()["result"]["isError"])
            self.assertFalse(seen)
            _, token = self.issue("library", KNOWLEDGE)
            tools = self.rpc(token).json()["result"]["tools"]
            self.assertEqual({t["name"] for t in tools}, set(LIBRARY) | {"get_my_task_summary","get_today_courses"})
            self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in tools))
            self.assertTrue(self.rpc(token, "prepare_task").json()["result"]["isError"])
            reply = self.rpc(token, "list_knowledge_documents", scope="shared").json()["result"]
            self.assertFalse(reply["isError"], reply)
            self.assertEqual(reply["structuredContent"]["documents"], [{"title":"示例.md"}])
            self.assertEqual(len(seen), 1)

    def test_workspace_reads_without_write_service(self):
        _, reader = self.issue("workspace", WORKSPACE)
        paths = []
        def fixture(req):
            paths.append(req.url.path)
            return httpx.Response(200, json={"data": {
                "memberId": 1, "day": "2026-01-01", "todo": 0, "due": 0, "review": 0, "courses": 1,
            }})
        with patch.object(httpx.MockTransport, "handle_async_request", new=self.mock_backend(fixture)):
            reply = self.rpc(reader, "get_my_dashboard").json()["result"]["structuredContent"]
            self.assertEqual(reply["courses"], 1)
            self.assertNotIn("memberId", reply)
            self.assertEqual(set(paths), {"/api/my/workbench"})

    def test_workspace_queries_do_not_promise_writes(self):
        _, token = self.issue("workspace", WORKSPACE)
        def fixture(req):
            data = {"memberId": 1, "todo": 0, "canCreate": True, "canUpload": True,
                    "taskId": 1, "roundId": 1, "revision": 1, "round": 1,
                    "status": "active", "delivery": "individual", "pending": [],
                    "rosterCurrent": True, "canSubmit": True}
            return httpx.Response(200, json={"data": data})
        with patch.object(httpx.MockTransport, "handle_async_request", new=self.mock_backend(fixture)):
            for name in ("get_my_permissions", "get_task_actions", "get_delivery_plan"):
                args = {} if name == "get_my_permissions" else {"task_id": 1}
                info = self.rpc(token, name, **args).json()["result"]["structuredContent"]
                self.assertIs(info["canPrepare"], False)
                if name == "get_my_permissions":
                    self.assertFalse(info["canCreate"] or info["canUpload"])
                if name == "get_delivery_plan":
                    self.assertTrue(info["suggestions"])
                    self.assertNotIn("tool", info["suggestions"][0])

    def test_client_bound_operation_and_retry(self):
        import json
        _, a = self.issue("full", ALL)
        _, b = self.issue("full", ALL)
        seen = []
        def fixture(req):
            if req.url.path != "/api/mcp/tasks":
                return self.site(req)
            self.assertNotIn("authorization", req.headers)
            body = json.loads(req.content)
            if body["method"] == "permissions":
                return httpx.Response(200, json={"data": {"memberId": 1}})
            seen.append(body)
            return httpx.Response(200, json={"data": {
                "operationId": body["id"], "state": "pending", "preview": {"ticket": "private"},
            }})
        with patch.object(httpx.MockTransport, "handle_async_request",
                          new=self.mock_backend(fixture)):
            for _ in range(2):
                result = self.rpc(a, "prepare_complete_task", task_id=7).json()["result"]
                self.assertNotIn("private", str(result))
                self.assertEqual(result["structuredContent"]["state"], "pending")
            key = seen[0]["id"]
            self.assertIn(key[-6:], result["structuredContent"]["chatConfirmation"])
            self.assertTrue(result["structuredContent"]["confirmationUrl"].endswith("/mcp/confirm/" + key))
            self.assertEqual(seen[1]["id"], key)
            for tool in ("get_operation_preview", "get_operation_status"):
                self.assertTrue(self.rpc(b, tool, operation_id=key).json()["result"]["isError"])
                self.assertFalse(self.rpc(a, tool, operation_id=key).json()["result"]["isError"])
            self.assertEqual([b["method"] for b in seen], ["prepare", "prepare", "preview", "status"])

    @staticmethod
    def mock_backend(callback):
        async def handle(transport, req):
            await req.aread()
            return callback(req)
        return handle

    def test_consent_scopes_and_independent_revoke(self):
        a, reader = self.issue()
        b, writer = self.issue("draft", target="http://localhost:55771/oauth")
        self.assertEqual(reader["scope"], READ)
        self.assertEqual(writer["scope"], BOTH)
        self.assertEqual({t["name"] for t in self.rpc(reader).json()["result"]["tools"]},
                         {"get_my_task_summary", "get_today_courses"})
        self.assertNotIn("hidden-teacher-marker", self.rpc(reader, "get_today_courses").text)
        self.assertIn("模拟课", self.rpc(reader, "get_today_courses").text)
        args = dict(title="模拟", description="测试", executor_names=["测试成员"])
        self.assertTrue(self.rpc(reader, "prepare_task", **args).json()["result"]["isError"])
        self.assertNotIn("/api/mcp/tasks", self.calls)
        self.assertEqual(len(self.rpc(writer).json()["result"]["tools"]), 5)
        self.assertTrue(self.rpc(writer, "confirm_task").json()["result"]["isError"])
        result = self.rpc(writer, "prepare_task", **args).json()["result"]["structuredContent"]
        self.assertFalse(result["published"])
        self.assertEqual(result["state"], "pending")
        self.assertNotIn("private", str(result))
        self.c.cookies.set(SESSION, "fixture")
        page = self.c.get(AUTH + "/manage")
        csrf = re.search('name="csrf" value="([^"]+)', page.text)[1]
        self.assertEqual(self.c.post(AUTH + "/manage", headers=BROWSER,
                                     data={"csrf": csrf, "revoke": b}).status_code, 200)
        self.assertEqual(self.rpc(writer).status_code, 401)
        self.assertEqual(self.rpc(reader).status_code, 200)
        self.active = False
        self.assertEqual(self.rpc(reader).status_code, 401)

    def test_default_client_scope_cannot_be_escalated(self):
        cid, token = self.issue(scopes=READ)
        self.assertEqual(self.c.post(AUTH + "/revoke", data={
            "client_id": cid, "token": token["access_token"]}).status_code, 200)
        self.assertEqual(self.rpc(token).status_code, 401)
        self.assertEqual(self.c.post(RESOURCE + "?access_token=none").status_code, 403)
        self.assertEqual(self.c.post(AUTH + "/register", content=b"x" * 8193,
                                     headers={"content-type": "application/json"}).status_code, 413)

    def test_drafts_bound_to_registration(self):
        _, first = self.issue("draft")
        _, second = self.issue("draft")
        draft = self.rpc(first, "prepare_task", title="模拟", description="测试",
                         executor_names=["测试成员"]).json()["result"]["structuredContent"]
        denied = self.rpc(second, "get_task_receipt", operation_id=draft["operationId"])
        self.assertIn("error", denied.json()["result"]["structuredContent"])
        self.assertEqual(self.calls.count("/api/mcp/tasks"), 1)

    def test_logout_during_code_exchange(self):
        self.issue(logout=True)

    def test_pinned_https_and_revoke_all(self):
        import os
        with patch.dict(os.environ, {"HENUBCI_PUBLIC_CLIENTS": '{"lab":"https://client.test/callback"}'}):
            with TestClient(create("lab.test", httpx.MockTransport(self.site), provider=DraftProvider),
                            base_url=ORIGIN) as client, patch.object(self, "c", client):
                _, first = self.issue(pinned="lab", target="https://client.test/callback")
                _, second = self.issue("draft")
                client.cookies.set(SESSION, "fixture")
                page = client.get(AUTH + "/manage")
                self.assertIn("lab · 仅查询", page.text)
                self.assertIn("本机应用 · 查询和生成草稿", page.text)
                form = {"csrf": re.search('name="csrf" value="([^"]+)', page.text)[1], "revoke_all": "yes"}
                self.assertEqual(client.post(AUTH + "/manage", data=form, headers=BROWSER).status_code, 200)
                for token in first, second:
                    self.assertEqual(self.rpc(token).status_code, 401)

    def test_logged_out_pages_can_be_sent_by_http11(self):
        for path in ("/consent", "/manage"):
            page = self.c.get(AUTH + path)
            for value in page.headers.values():
                self.assertEqual(value, value.strip())
            self.assertTrue(page.headers["content-security-policy"].endswith("form-action 'self'"))

    def test_refresh_and_replay(self):
        cid, token = self.issue()
        form = dict(grant_type="refresh_token", client_id=cid, resource=URL, refresh_token=token["refresh_token"])
        self.assertEqual(self.c.post(AUTH + "/token", data=form | dict(scope=BOTH)).status_code, 400)
        fresh = self.c.post(AUTH + "/token", data=form).json()
        self.assertEqual(fresh["scope"], READ)
        self.assertEqual(self.rpc(fresh).status_code, 200)
        self.assertEqual(self.rpc(token).status_code, 401)
        self.assertGreaterEqual(self.c.post(AUTH + "/token", data=form).status_code, 400)
        self.assertEqual(self.rpc(fresh).status_code, 401)

    def test_denied_and_wrong_target(self):
        self.issue("deny")
        self.issue("draft", scopes=READ)
        self.issue(resource=ORIGIN + "/ai/mcp")
        self.issue(code_verifier="x" * 48)
        self.issue(redirect_uri=TARGET + "extra")
        for callback in ["https://other.invalid/", "http://localhost:99999/cb",
                         "http://127.0.0.1.fake:5432/", TARGET + "?token=q"]:
            self.assertEqual(self.register(callback).status_code, 400)
        self.assertEqual(self.c.post(RESOURCE).status_code, 401)
        for invalid in [URL + "?test", "http://lab.test/connect/mcp", ORIGIN + "/ai/mcp"]:
            with self.assertRaisesRegex(Exception, "HTTPS"):
                endpoint(invalid)


class PortableFlow(unittest.IsolatedAsyncioTestCase):
    async def test_proxy_guides(self):
        from mcp.types import Tool
        from henubci_mcp.remote_catalog import SUPPORTED
        tools=[Tool(name=n,inputSchema={"type":"object"}) for n in SUPPORTED]
        async with create_connected_server_and_client_session(proxy(None,tools)) as client:
            self.assertEqual(len((await client.list_prompts()).prompts),5)
            self.assertTrue((await client.get_prompt("meeting_plan")).messages)
            guides=(await client.list_resources()).resources
            self.assertEqual(len(guides),5)
            self.assertIn("start_here", {p.name for p in guides})
            self.assertTrue((await client.read_resource(guides[0].uri)).contents[0].text)

    async def test_real_sdk_discovery_and_loopback(self):
        from .test_claude import ConnectorTests
        fixture = ConnectorTests()
        fixture.calls, fixture.active = [], True
        app = create("lab.test", httpx.MockTransport(fixture.site), provider=MultiProvider)
        transport = httpx.ASGITransport(app=app)

        async def simulate_browser(url):
            async with httpx.AsyncClient(transport=transport, base_url=ORIGIN, cookies={SESSION: "fixture"}) as browser:
                page = await browser.get(url, follow_redirects=True)
                form = {"csrf": re.search('name="csrf" value="([^"]+)', page.text)[1], "choice": "read"}
                jump = await browser.post(AUTH + "/consent", data=form, headers=BROWSER)
                target = jump.headers["location"]
                self.assertTrue(target.startswith("http://127.0.0.1:"))
                async with httpx.AsyncClient(trust_env=False) as loop:
                    self.assertEqual((await loop.get(target)).status_code, 200)
                return True

        def open_browser(url):
            return asyncio.run_coroutine_threadsafe(simulate_browser(url), event_loop).result(6)

        event_loop = asyncio.get_running_loop()
        async with app_for_test(app), authorized(URL, transport=transport) as client:
            with patch("webbrowser.open", open_browser):
                async with asyncio.timeout(12), streamable_http_client(URL, http_client=client, terminate_on_close=False) as (r,w,_):
                    async with ClientSession(r,w) as session:
                        await session.initialize()
                        self.assertEqual(len((await session.list_tools()).tools), 2)
                        self.assertFalse((await session.call_tool("get_my_task_summary", {})).isError)
                        bridge = proxy(session, (await session.list_tools()).tools)
                        async with create_connected_server_and_client_session(bridge) as local:
                            self.assertEqual(len((await local.list_tools()).tools), 2)
                            reply = await local.call_tool("get_my_task_summary", {})
                            self.assertEqual(reply.structuredContent["counts"]["todo"], 0)
                            self.assertTrue((await local.call_tool("prepare_task", {})).isError)


@asynccontextmanager
async def app_for_test(app):
    receive = asyncio.Queue()
    send = asyncio.Queue()
    task = asyncio.create_task(app(dict(type="lifespan"), receive.get, send.put))
    await receive.put(dict(type="lifespan.startup"))
    assert (await asyncio.wait_for(send.get(), 5))["type"] == "lifespan.startup.complete"
    try:
        yield
    finally:
        await receive.put(dict(type="lifespan.shutdown"))
        await asyncio.wait_for(task, 5)


class ChatDecisionRegression(unittest.TestCase):
    def test_chat_cancel_is_accepted_by_guard(self):
        import inspect
        from .chat import Chat
        source = inspect.getsource(Chat.check_decision)
        self.assertIn('"cancel"', source)
