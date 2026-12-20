"""HTTP protocol tests through ASGI. No browser, network or real identity."""

import base64
import hashlib
import logging
import secrets
import unittest
import httpx

from examples.remote_lab import (
    Laboratory,
    CLIENT,
    CALLBACK,
    RESOURCE,
    ISSUER,
    BASE,
    SCOPE,
)


def session(app, origin):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=origin,
        trust_env=False,
        follow_redirects=False,
    )


def isolated(test):
    async def run(self):
        logger = logging.getLogger("httpx")
        self.addCleanup(logger.setLevel, logger.level)
        logger.setLevel(logging.WARNING)
        self.lab = Laboratory()
        app = self.lab.resource()
        async with app.router.lifespan_context(app), session(app, BASE) as self.mcp:
            await test(self)

    return run


class RemoteTest(unittest.IsolatedAsyncioTestCase):
    async def rpc(self, token=None, method="tools/list", params=None, **headers):
        if token:
            headers["Authorization"] = "Bearer " + token
        headers["Accept"] = "application/json, text/event-stream"
        return await self.mcp.post(
            "/mcp",
            headers=headers,
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        )

    async def grant(self, user="demo-a", consent=True, **overrides):
        auth = await self.enterAsyncContext(
            session(self.lab.issuer(subject=user, consent=consent), ISSUER)
        )
        meta = (await auth.get("/.well-known/oauth-authorization-server")).json()
        self.assertEqual(meta["issuer"], ISSUER)
        self.assertIn("S256", meta["code_challenge_methods_supported"])
        state = secrets.token_urlsafe(24)
        verifier = secrets.token_urlsafe(48)
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .decode()
            .rstrip("=")
        )
        common = dict(resource=RESOURCE, client_id=CLIENT, redirect_uri=CALLBACK)
        params = dict(
            **common,
            code_challenge=challenge,
            code_challenge_method="S256",
            state=state,
            response_type="code",
            scope=SCOPE,
        )
        response = await auth.get(
            meta["authorization_endpoint"], params=params | overrides
        )
        if overrides or not consent:
            self.assertEqual(response.status_code, 400)
            self.assertNotIn("location", response.headers)
            return
        self.assertEqual(response.status_code, 302)
        target = httpx.URL(response.headers["location"])
        self.assertEqual(str(target.copy_with(query=None)), CALLBACK)
        self.assertEqual(
            (target.params["iss"], target.params["state"]), (ISSUER, state)
        )
        return auth, dict(
            **common,
            grant_type="authorization_code",
            code=target.params["code"],
            code_verifier=verifier,
        )

    async def login(self, user):
        auth, data = await self.grant(user)
        result = await auth.post("/token", data=data)
        self.assertEqual(result.status_code, 200)
        self.assertEqual((await auth.post("/token", data=data)).status_code, 400)
        return auth, result.json()["access_token"]

    @isolated
    async def test_discovery_and_no_authority(self):
        result = await self.rpc()
        self.assertEqual(result.status_code, 401)
        path = "/.well-known/oauth-protected-resource/mcp"
        self.assertIn(BASE + path, result.headers["www-authenticate"])
        meta = (await self.mcp.get(path)).json()
        self.assertEqual(meta["resource"], RESOURCE)
        self.assertEqual(meta["authorization_servers"][0].rstrip("/"), ISSUER)
        self.assertEqual((await self.rpc("invalid")).status_code, 401)

    @isolated
    async def test_consent_pkce_and_binding(self):
        await self.grant(consent=False)
        for values in (
            dict(code_challenge_method="plain"),
            dict(redirect_uri=BASE),
            dict(client_id="other"),
            dict(resource=BASE),
            dict(scope="tasks:write"),
        ):
            await self.grant(**values)
        for values in (
            dict(code_verifier="x" * 64),
            dict(client_id="other"),
            dict(redirect_uri=BASE),
            dict(resource=BASE),
        ):
            auth, data = await self.grant()
            self.assertEqual(
                (await auth.post("/token", data=data | values)).status_code, 400
            )
        self.assertFalse(self.lab.tokens)

    @isolated
    async def test_identity_and_revocation(self):
        for user, expected in (("demo-a", "模拟任务甲"), ("demo-b", "模拟任务乙")):
            auth, key = await self.login(user)
            result = (await self.rpc(key)).json()["result"]
            self.assertEqual([t["name"] for t in result["tools"]], ["list_my_tasks"])
            response = await self.rpc(
                key, "tools/call", {"name": "list_my_tasks", "arguments": {}}
            )
            self.assertEqual(
                response.json()["result"]["structuredContent"]["tasks"], [expected]
            )
            await auth.post("/revoke", data=dict(client_id=CLIENT, token=key))
            self.assertEqual((await self.rpc(key)).status_code, 401)

    @isolated
    async def test_scope_audience_origin_and_disabled(self):
        _, key = await self.login("demo-a")
        original = self.lab.tokens[key]
        self.assertEqual(
            (await self.rpc(key, Origin="https://other.invalid")).status_code, 403
        )
        for update in (
            dict(expires_at=1),
            dict(resource=ISSUER),
            dict(claims={}),
            dict(scopes=[]),
        ):
            self.lab.tokens[key] = original.model_copy(update=update)
            self.assertEqual(
                (await self.rpc(key)).status_code, 403 if "scopes" in update else 401
            )
        self.lab.tokens[key] = original
        self.lab.enabled.remove("demo-a")
        self.assertEqual((await self.rpc(key)).status_code, 401)
