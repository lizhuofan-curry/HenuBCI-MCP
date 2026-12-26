"""Exercise compatibility and isolation without opening sockets or logging in."""
import unittest
from unittest.mock import patch

import httpx
from starlette.testclient import TestClient

from . import claude, claude_auth, gateway
from .app import SESSION


class Routes(unittest.TestCase):
    def client(self, provider):
        def upstream(req):
            self.fail(f"unexpected site call {req.url.path}")
        app = claude.create("lab.test", httpx.MockTransport(upstream), provider=provider)
        return self.enterContext(TestClient(app, base_url="https://lab.test"))

    def setUp(self):
        self.enterContext(patch.dict("os.environ", {
            "HENUBCI_PUBLIC_CLIENTS": "", "MCP_OAUTH_STORE": "", "MCP_OAUTH_STORE_KEY": "",
        }))

    def test_factory_healthz_matches_enabled_mode(self):
        for mode in ("read_only", "drafts", "chat"):
            flags = {"PUBLIC_HOST": "lab.test", "MCP_REMOTE_CHAT_SECRET": "1" * 64,
                     "MCP_GATEWAY_CHAT": "1" if mode == "chat" else "0",
                     "MCP_GATEWAY_DRAFTS": "1" if mode == "drafts" else "0"}
            with self.subTest(mode=mode), patch.dict("os.environ", flags):
                with TestClient(gateway.factory(), base_url="https://lab.test") as c:
                    response = c.get("/healthz")
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json(), {"status": "ok", "service": "henubci-mcp-gateway",
                                                       "mode": mode, "resource": "/connect/mcp"})
                    self.assertIn("no-store", response.headers["cache-control"])
                    self.assertEqual(c.head("/healthz").content, b"")
                    self.assertEqual(c.post("/healthz").status_code, 405)
                    self.assertEqual(c.get("/connect/mcp").status_code, 401)

    def test_legacy_and_generic_endpoints_do_not_shadow_each_other(self):
        for provider, own, other in [(claude_auth.Provider, claude_auth, gateway),
                                      (gateway.MultiProvider, gateway, claude_auth)]:
            with self.subTest(provider=provider):
                c = self.client(provider)
                self.assertEqual(c.get(own.RESOURCE).status_code, 401)
                self.assertEqual(c.get(other.RESOURCE).status_code, 404)
                self.assertEqual(c.get(other.AUTH + "/manage").status_code, 404)
                self.assertEqual(c.get(claude_auth.PRM + other.RESOURCE).status_code, 404)
                meta = c.get(claude_auth.PRM + own.RESOURCE).json()
                self.assertEqual(meta["resource"], "https://lab.test" + own.RESOURCE)
                self.assertEqual(c.get(own.RESOURCE + "?ignore=yes").status_code, 403)
                self.assertEqual(c.get(own.RESOURCE, headers={"host": "example.test"}).status_code, 403)
                status = c.post(own.RESOURCE, headers={"origin": "https://claude.ai"}).status_code
                self.assertEqual(status, 401 if own is claude_auth else 403)

    def test_browser_and_token_forms_preserve_strict_limits(self):
        for provider, auth in [(claude_auth.Provider, claude_auth.AUTH),
                               (gateway.MultiProvider, gateway.AUTH)]:
            with self.subTest(provider=provider):
                c = self.client(provider)
                c.cookies.set(SESSION, "fixture")
                for suffix in ["/consent", "/manage", "/token", "/revoke"]:
                    target = auth + suffix
                    headers = {"origin": "https://lab.test", "content-type": "application/x-www-form-urlencoded"}
                    self.assertEqual(c.post(target, headers=headers, content="k=1&k=2").status_code, 400)
                    self.assertEqual(c.post(target, headers=headers, content="x" * 8193).status_code, 413)
                    self.assertEqual(c.post(target, headers={"origin": "https://lab.test"}, json={}).status_code, 415)
                    self.assertEqual(c.get(target, headers={"authorization": "Bearer demo"}).status_code, 403)
