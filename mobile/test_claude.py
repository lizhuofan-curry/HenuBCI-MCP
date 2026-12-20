import base64
import hashlib
import re
import secrets
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from starlette.testclient import TestClient

from .app import SESSION
from .claude import create
from .claude_auth import AS, AUTH, CALLBACK, CIMD, PRM, RESOURCE, SCOPE

ORIGIN = "https://lab.test"
BROWSER = {"origin": ORIGIN}


class ConnectorTests(unittest.TestCase):
    def setUp(self):
        self.active = True
        self.calls = []
        self.c = self.enterContext(
            TestClient(create("lab.test", httpx.MockTransport(self.site)), base_url=ORIGIN)
        )
        self.verifier = secrets.token_urlsafe(48)
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        self.q = {
            "client_id": CIMD,
            "redirect_uri": CALLBACK,
            "resource": ORIGIN + RESOURCE,
            "scope": SCOPE,
            "response_type": "code",
            "state": "test-state",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }

    def site(self, request):
        self.assertEqual(request.url.host, "app")
        self.assertNotIn("authorization", request.headers)
        self.assertEqual(request.headers["cookie"], SESSION + "=fixture")
        self.calls.append(request.url.path)
        if not self.active:
            return httpx.Response(401)
        if request.url.path == "/api/auth/get-session":
            return httpx.Response(200, json={"user": {"id": "u", "name": "A<test>"}})
        if request.url.path == "/api/students":
            return httpx.Response(
                200, json={"data": [{"id": 2, "name": "测试成员", "studentNo": "private"}]}
            )
        if request.url.path == "/api/mcp/tasks":
            import json

            cmd = json.loads(request.content)
            self.assertEqual(cmd["method"], "prepare")
            self.assertEqual(cmd["input"]["action"], "create")
            self.assertEqual(cmd["input"]["task"]["directIds"], [2])
            return httpx.Response(
                200,
                json={
                    "data": {
                        "operationId": cmd["id"],
                        "state": "pending",
                        "action": "create",
                        "expiresAt": "soon",
                        "preview": {"secret": "private"},
                    }
                },
            )
        self.assertEqual(request.url.path, "/api/my/workbench")
        return httpx.Response(200, json={"data": {"todo": 0, "due": 0, "review": 0, "rows": []}})

    def consent(self):
        self.c.cookies.set(SESSION, "fixture")
        page = self.c.get(AUTH + "/authorize", params=self.q)
        self.assertIn("A&lt;test&gt;", page.text)
        self.assertEqual(page.headers["referrer-policy"], "same-origin")
        self.assertIn("no-store", page.headers["cache-control"])
        return {"csrf": re.search('name="csrf" value="([^"]+)', page.text)[1], "choice": "allow"}

    def code(self):
        form = self.consent()
        r = self.c.post(AUTH + "/consent", headers=BROWSER, data=form, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertTrue(r.headers["location"].startswith(CALLBACK + "?"))
        q = parse_qs(urlsplit(r.headers["location"]).query)
        self.assertEqual(q["state"], [self.q["state"]])
        self.c.cookies.clear()
        return {
            "grant_type": "authorization_code",
            "client_id": CIMD,
            "redirect_uri": CALLBACK,
            "resource": ORIGIN + RESOURCE,
            "code": q["code"][0],
            "code_verifier": self.verifier,
        }

    def token(self):
        return self.c.post(AUTH + "/token", data=self.code()).json()

    def rpc(self, token, method="tools/list", **params):
        return self.c.post(
            RESOURCE,
            headers={
                "authorization": "Bearer " + token["access_token"],
                "accept": "application/json, text/event-stream",
            },
            json={"id": 1, "jsonrpc": "2.0", "method": method, "params": params},
        )

    def test_discovery_and_no_cookie_fallback(self):
        self.c.cookies.set(SESSION, "fixture")
        r = self.c.post(RESOURCE, json={})
        self.assertEqual(r.status_code, 401)
        self.assertIn(ORIGIN + PRM + RESOURCE, r.headers["www-authenticate"])
        self.assertEqual(self.c.get(PRM + RESOURCE).json()["resource"], ORIGIN + RESOURCE)
        meta = self.c.get(AS).json()
        self.assertEqual(meta["code_challenge_methods_supported"], ["S256"])
        self.assertTrue(meta["client_id_metadata_document_supported"])
        self.assertEqual(self.c.get(AS, headers={"host": "wrong.test"}).status_code, 403)
        self.assertEqual(self.c.post(RESOURCE, headers={"origin": "https://other.test"}).status_code, 403)
        self.assertFalse(self.calls)

    def test_exact_redirect_and_consent(self):
        for invalid in (
            {"client_id": "untrusted"},
            {"redirect_uri": CALLBACK + "/"},
            {"resource": ORIGIN},
            {"scope": "admin"},
            {"code_challenge_method": "plain"},
            {"state": ""},
        ):
            self.assertEqual(self.c.get(AUTH + "/authorize", params=self.q | invalid).status_code, 400)
        self.assertIn("登录 HenuBCI", self.c.get(AUTH + "/authorize", params=self.q).text)
        form = self.consent()
        self.assertEqual(self.c.post(AUTH + "/consent", data=form).status_code, 403)
        self.assertEqual(
            self.c.post(AUTH + "/consent", headers=BROWSER, data=form | {"csrf": "x"}).status_code, 403
        )
        denied = self.c.post(
            AUTH + "/consent", headers=BROWSER, data=form | {"choice": "deny"}, follow_redirects=False
        )
        self.assertIn("error=access_denied", denied.headers["location"])
        self.assertNotIn("code=", denied.headers["location"])

    def test_pkce_resource_and_replay(self):
        data = self.code()
        for bad in (
            {"resource": ORIGIN},
            {"redirect_uri": CALLBACK + "/"},
            {"client_id": "henubci-claude"},
            {"code_verifier": "x" * 43},
        ):
            self.assertEqual(self.c.post(AUTH + "/token", data=data | bad).status_code, 400)
        response = self.c.post(AUTH + "/token", data=data)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertEqual(self.c.post(AUTH + "/token", data=data).status_code, 400)

    def test_rotation_and_reuse(self):
        t = self.token()
        form = {"grant_type": "refresh_token", "client_id": CIMD, "refresh_token": t["refresh_token"]}
        new = self.c.post(AUTH + "/token", data=form).json()
        self.assertNotEqual(t["refresh_token"], new["refresh_token"])
        self.assertEqual(self.rpc(t).status_code, 401)
        self.assertEqual(self.rpc(new).status_code, 200)
        self.assertEqual(self.c.post(AUTH + "/token", data=form).status_code, 400)
        self.assertEqual(self.rpc(new).status_code, 401)

    def test_expiry_logout_and_revocation(self):
        t = self.token()
        with patch("mobile.claude_auth.time.time", return_value=4102444800):
            self.assertEqual(self.rpc(t).status_code, 401)
        t = self.token()
        self.c.post(AUTH + "/revoke", data={"client_id": CIMD, "token": t["refresh_token"]})
        self.assertEqual(self.rpc(t).status_code, 401)
        t = self.token()
        self.active = False
        self.assertEqual(self.rpc(t).status_code, 401)
        self.assertEqual(
            self.c.post(
                AUTH + "/token",
                data={
                    "grant_type": "refresh_token",
                    "client_id": CIMD,
                    "refresh_token": t["refresh_token"],
                },
            ).status_code,
            400,
        )

    def test_browser_revocation(self):
        t = self.token()
        self.c.cookies.set(SESSION, "fixture")
        page = self.c.get(AUTH + "/manage")
        csrf = re.search('name="csrf" value="([^"]+)', page.text)[1]
        self.assertEqual(
            self.c.post(
                AUTH + "/manage", headers=BROWSER, data={"csrf": csrf, "choice": "revoke"}
            ).status_code,
            200,
        )
        self.assertEqual(self.rpc(t).status_code, 401)

    def test_tools_only_create_preview(self):
        t = self.token()
        listing = self.rpc(t).json()["result"]["tools"]
        self.assertEqual(
            {v["name"] for v in listing},
            {"get_my_task_summary", "find_executor", "prepare_task", "get_task_receipt"},
        )

        def call(tool, **kwargs):
            r = self.rpc(t, "tools/call", name=tool, arguments=kwargs)
            self.assertNotIn("private", r.text)
            return r.json()["result"]["structuredContent"]

        self.assertEqual(call("get_my_task_summary")["tasks"], [])
        self.assertEqual(call("find_executor", name="测试成员")["matches"][0]["id"], 2)
        inputs = {"title": "模拟", "description": "测试", "executor_names": ["测试成员"]}
        draft = call("prepare_task", **inputs)
        self.assertFalse(draft["published"])
        self.assertTrue(draft["confirmUrl"].startswith(ORIGIN + "/mcp/confirm/"))
        self.assertEqual(draft, call("prepare_task", **inputs))
        self.assertIn("error", call("get_task_receipt", operation_id="unknown"))
