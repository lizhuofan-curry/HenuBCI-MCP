"""Offline boundary tests, no real credentials, service or desktop."""

import json
from time import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs
import httpx

from henubci_mcp.remote import Resource, SCOPE
from henubci_mcp.tasks.approval import Approver, Problem
from henubci_mcp.tasks.business import Course

ORIGIN = "https://example.invalid"
URI = ORIGIN + "/mcp"
ISSUER = "https://auth.invalid"


class Authorization(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.claims = dict(
            active=True,
            token_type="Bearer",
            client_id="desktop",
            iss=ISSUER,
            sub="subject-1",
            exp=int(time()) + 90,
            scope=SCOPE,
            aud=URI,
        )
        self.requests = 0

        def receive(req):
            self.requests += 1
            self.assertEqual(str(req.url), ISSUER + "/check")
            self.assertEqual(req.method, "POST")
            self.assertTrue(req.headers["authorization"].startswith("Basic "))
            self.assertEqual(
                parse_qs(req.content.decode()),
                {"token": ["synthetic"], "token_type_hint": ["access_token"]},
            )
            return httpx.Response(200, json=self.claims)

        self.settings = dict(
            issuer=ISSUER,
            endpoint=ISSUER + "/check",
            resource=URI,
            client="resource",
            secret="fixture",
            allowed_client="desktop",
            members={"subject-1": 42},
            transport=httpx.MockTransport(receive),
        )

    async def test_http_resource_denies_missing_revoked_and_wrong_scope(self):
        app = Resource(**self.settings).app()
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url=ORIGIN
            ) as client,
        ):

            async def rpc(**extra):
                return await client.post(
                    "/mcp",
                    headers={"Accept": "application/json, text/event-stream", **extra},
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": "get_remote_identity", "arguments": {}},
                    },
                )

            self.assertEqual((await rpc()).status_code, 401)
            self.assertEqual(self.requests, 0)
            headers = {"Authorization": "Bearer synthetic"}
            result = await rpc(**headers)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(
                result.json()["result"]["structuredContent"], {"memberId": 42}
            )
            self.assertNotIn("subject-1", result.text)
            self.claims["scope"] = "other"
            self.assertEqual((await rpc(**headers)).status_code, 403)
            self.claims.update(scope=SCOPE, active=False)
            self.assertEqual((await rpc(**headers)).status_code, 401)
            self.assertEqual(self.requests, 3)

    async def test_wrong_bindings_and_expiry(self):
        verifier = Resource(**self.settings)
        base = self.claims.copy()
        for change in (
            dict(active=1),
            dict(iss=ORIGIN),
            dict(sub="unknown"),
            dict(aud=[URI, ORIGIN]),
            dict(client_id="other"),
            dict(exp=0),
            dict(nbf=int(time()) + 100),
            dict(scope=[SCOPE]),
            dict(token_use="refresh"),
        ):
            self.claims = base | change
            self.assertIsNone(await verifier.verify_token("synthetic"))
        self.claims = base | dict(aud=[URI])
        self.assertIsNotNone(await verifier.verify_token("synthetic"))

    async def test_only_explicit_unbound_bearer_tokens(self):
        verifier = Resource(**self.settings)
        self.claims.pop("token_type")
        self.assertIsNone(await verifier.verify_token("synthetic"))
        self.claims.update(token_type="DPoP")
        self.assertIsNone(await verifier.verify_token("synthetic"))
        self.claims.update(token_type="Bearer", cnf={"jkt": "test-bound"})
        self.assertIsNone(await verifier.verify_token("synthetic"))

    async def test_fail_closed_on_bad_config_or_provider(self):
        for overrides in (
            dict(endpoint="http://auth.invalid"),
            dict(resource=ORIGIN),
            dict(members={}),
            dict(secret=""),
        ):
            with self.assertRaises(ValueError):
                Resource(**(self.settings | overrides))

        def timeout(req):
            raise httpx.ReadTimeout("fixture")

        for handler in (
            timeout,
            lambda req: httpx.Response(302, headers={"Location": ORIGIN}),
            lambda req: httpx.Response(200, text="<html>"),
            lambda req: httpx.Response(500, json=self.claims),
        ):
            verifier = Resource(
                **(self.settings | dict(transport=httpx.MockTransport(handler)))
            )
            self.assertIsNone(await verifier.verify_token("synthetic"))


class Independent(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.actor = 1
        self.http = []
        self.course = dict(
            semesterId=1,
            startPeriod=1,
            endPeriod=2,
            name="示例",
            weekday=2,
            weeks=[1, 2],
        )
        self.response = dict(
            source="henu",
            errorCount=0,
            rows=[dict(errors=[], course=self.course)],
            validCourses=[self.course],
        )

        def receive(req):
            self.http.append(req.method)
            if req.url.path == "/api/my/henu-sync":
                self.assertEqual(
                    json.loads(req.content),
                    dict(studentId="demo", password="private-fixture"),
                )
            return httpx.Response(200, json={"data": self.response})

        def call(name, args):
            self.calls.append((name, args))
            if name == "get_my_permissions":
                return {"data": {"memberId": self.actor, "approvalOrigin": ORIGIN}}
            self.assertEqual(name, "prepare_schedule_import")
            Course.model_validate(args["courses"][0])
            return {"data": {"state": "pending"}}

        client = httpx.Client(transport=httpx.MockTransport(receive), base_url=ORIGIN)
        self.addCleanup(client.close)
        self.a = Approver(client, 1, call)
        self.a.username = "demo"

    def sync(self, word="SYNC"):
        with (
            patch("builtins.input", return_value=word),
            patch("getpass.getpass", return_value="private-fixture"),
            patch("builtins.print"),
        ):
            return self.a.sync()

    def test_school_data_is_only_a_preview(self):
        self.assertEqual(self.sync(), {"state": "pending"})
        self.assertEqual(self.http, ["POST"])
        self.assertNotIn("private-fixture", str(self.calls))
        self.assertNotIn("demo", str(self.calls))
        self.assertEqual(self.calls[-1][0], "prepare_schedule_import")

    def test_no_partial_import(self):
        with self.assertRaises(Problem):
            self.sync("")
        self.assertFalse(self.http)
        for override in (
            dict(errorCount=1),
            dict(validCourses=[]),
            dict(rows=[]),
            dict(source="text"),
        ):
            with patch.dict(self.response, override), self.assertRaises(Problem):
                self.sync()
        self.assertTrue(all(name == "get_my_permissions" for name, _ in self.calls))

    def test_cleanup_rechecks_owner_and_metadata(self):
        key = "10000000-0000-4000-8000-000000000001"
        self.response = {"files": [{"id": key, "name": "a"}]}
        view, finish = self.a.cleanup(key)
        self.assertFalse(finish("decline")["deleted"])
        self.response["files"][0]["name"] = "b"
        with self.assertRaises(Problem):
            finish("accept")
        self.actor = 2
        with self.assertRaises(Problem):
            finish("accept")
        self.assertNotIn("DELETE", self.http)
