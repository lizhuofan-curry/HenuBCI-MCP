"""All identities, credentials and HTTP calls are local test fixtures."""
import json
import os
import re
import secrets
import sqlite3
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import httpx
from starlette.testclient import TestClient

from .app import SESSION
from .claude import create
from .claude_auth import Grant, random_key
from .gateway import ALL, AUTH, BOTH, READ, WORKSPACE, CHAT, MultiProvider, ChatProvider
from .grant_store import REMEMBER_TTL
from . import test_gateway
from .test_gateway import BROWSER, ORIGIN, TARGET, URL


@unittest.skipUnless(os.name == "posix", "The remote gateway runs on a POSIX host")
class StoreTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "private" / "grants.sqlite3"
        self.key = secrets.token_hex(32)
        self.enterContext(patch.dict(os.environ, {
            "MCP_OAUTH_STORE": str(self.path), "MCP_OAUTH_STORE_KEY": self.key,
            "HENUBCI_PUBLIC_CLIENTS": "{}",
        }))

    def start(self):
        provider = MultiProvider(ORIGIN)
        self.addCleanup(provider.store.close)
        return provider

    @staticmethod
    def add(provider, scope=READ, *, member="fixture-user", client=None, remember=True):
        until = int(time.time()) + REMEMBER_TTL
        if client is None:
            client = "native-" + random_key()
            provider.clients[client] = TARGET
            provider.temporary[client] = until + 120
        grant = Grant(member, SESSION + "=private-fixture", client, until, scope=scope,
                      remember=remember, device="我的手机")
        provider.grants[member, client] = grant
        provider.issue(grant)
        return grant

    def test_store_is_opt_in_private_and_exclusive(self):
        with patch.dict(os.environ, MCP_OAUTH_STORE="", MCP_OAUTH_STORE_KEY=""):
            self.assertIsNone(MultiProvider(ORIGIN).store)
        for config in ({"MCP_OAUTH_STORE_KEY": ""}, {"MCP_OAUTH_STORE_KEY": "not-a-key"},
                       {"MCP_REMOTE_CHAT_SECRET": self.key}, {"BETTER_AUTH_SECRET": self.key},
                       {"MCP_OAUTH_STORE": "relative.db"}, {"MCP_OAUTH_STORE": ""}):
            with self.subTest(fields=list(config)), patch.dict(os.environ, config):
                with self.assertRaises(ValueError):
                    MultiProvider(ORIGIN)
        provider = self.start()
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)
        with self.assertRaises(ValueError):
            MultiProvider(ORIGIN)
        provider.store.close()
        alias = self.path.with_name("alias")
        alias.symlink_to(self.path)
        with patch.dict(os.environ, MCP_OAUTH_STORE=str(alias)), self.assertRaises(ValueError):
            MultiProvider(ORIGIN)
        self.path.chmod(0o640)
        with self.assertRaises(ValueError):
            MultiProvider(ORIGIN)
        self.path.chmod(0o600)
        self.path.parent.chmod(0o750)
        with self.assertRaises(ValueError):
            MultiProvider(ORIGIN)

    def test_only_explicit_oauth_queries_restore_without_pending_work(self):
        provider = self.start()
        allowed = [self.add(provider, scope) for scope in (READ, WORKSPACE)]
        allowed[0].drafts[b"draft"] = "not-for-storage"
        allowed[0].operations["op"] = "not-for-storage"
        allowed[0].recent.append((time.time(), "get_today_courses", "成功"))
        for scope in (BOTH, ALL, WORKSPACE + " tasks:chat"):
            self.add(provider, scope)
        self.add(provider, client="pat:fixture")
        self.add(provider, remember=False)
        self.add(provider).until = 1
        provider.store.save(provider)
        writes = provider.store.db.total_changes
        provider.store.save(provider)
        self.assertEqual(provider.store.db.total_changes, writes)
        provider.store.close()
        encrypted = self.path.read_bytes()
        for marker in (b"private-fixture", b"fixture-user", TARGET.encode(), allowed[0].access.hex().encode(),
                       allowed[0].client.encode(), self.key.encode()):
            self.assertNotIn(marker, encrypted)
        restored = self.start()
        self.assertEqual(len(restored.grants), 2)
        self.assertEqual(len(restored.temporary), 2)
        for grant in allowed:
            row = restored.grants[grant.member, grant.client]
            self.assertEqual(row.device, grant.device)
            self.assertEqual(row.cookie, grant.cookie)
            self.assertEqual(row.refresh, grant.refresh)
            self.assertEqual(restored.clients[row.client], TARGET)
            self.assertFalse(row.drafts or row.operations or row.recent or restored.codes or restored.flows)
        restored.store.close()
        with patch("time.time", return_value=time.time() + REMEMBER_TTL + 1):
            expired = self.start()
            self.assertFalse(expired.grants or expired.temporary)
            expired.store.close()
        self.assertFalse(self.start().grants)

    def test_changed_callbacks_revoke_and_never_replace_pinned_clients(self):
        with patch.dict(os.environ, HENUBCI_PUBLIC_CLIENTS='{"pinned":"https://client.test/old"}'):
            provider = self.start()
            self.add(provider, client="pinned")
            native = self.add(provider)
            provider.store.save(provider)
            provider.store.close()
        changed = {"pinned": "https://client.test/new", native.client: "https://client.test/other"}
        with patch.dict(os.environ, HENUBCI_PUBLIC_CLIENTS=json.dumps(changed)):
            provider = self.start()
            self.assertEqual(provider.clients, changed)
            self.assertFalse(provider.grants or provider.temporary)
            provider.store.close()
        self.assertFalse(self.start().grants)

    def test_wrong_key_origin_or_corrupt_record_never_falls_back_to_empty_store(self):
        provider = self.start()
        self.add(provider)
        provider.store.save(provider)
        provider.store.close()
        with patch.dict(os.environ, MCP_OAUTH_STORE_KEY=secrets.token_hex(32)):
            with self.assertRaises(ValueError):
                MultiProvider(ORIGIN)
        with self.assertRaises(ValueError):
            MultiProvider("https://another.test")
        provider = self.start()
        self.assertEqual(len(provider.grants), 1)
        with provider.store.db:
            provider.store.db.execute("UPDATE grants SET sealed=zeroblob(64)")
        provider.store.close()
        with self.assertRaises(ValueError):
            MultiProvider(ORIGIN)

    def test_failed_rotation_blocks_reloading_old_tokens(self):
        provider = self.start()
        grant = self.add(provider)
        provider.store.save(provider)
        grant.spent.add(grant.refresh)
        provider.issue(grant)
        with patch.object(provider.store, "_seal", side_effect=sqlite3.OperationalError("fixture")):
            with self.assertRaises(ValueError):
                provider.store.save(provider)
        self.assertFalse(provider.grants)
        with self.assertRaises(ValueError):
            MultiProvider(ORIGIN)

    # Reuse the normal OAuth test client, including PKCE, real handlers and CSRF.
    register = test_gateway.Gateway.register
    rpc = test_gateway.Gateway.rpc
    site = test_gateway.Gateway.site

    @contextmanager
    def server(self, provider=MultiProvider):
        self.calls, self.active = [], True
        app = create("lab.test", httpx.MockTransport(self.site), provider=provider)
        with TestClient(app, base_url=ORIGIN) as self.c:
            yield

    def authorize(self, device, scopes=WORKSPACE, **kwargs):
        post = self.c.post

        def with_consent(path, **options):
            if path == AUTH + "/consent":
                options["data"].update(device=device, remember="yes")
            return post(path, **options)

        with patch.object(self.c, "post", with_consent):
            return test_gateway.Gateway.issue(self, scopes=scopes, **kwargs)

    def refresh(self, client, token):
        return self.c.post(AUTH + "/token", data={
            "client_id": client, "grant_type": "refresh_token", "resource": URL,
            "refresh_token": token["refresh_token"],
        })

    def test_devices_revoke_logout_and_replay_across_restarts(self):
        with self.server():
            first, old = self.authorize("<移动端>", choice="workspace")
            second, laptop = self.authorize("实验室电脑")
            _, transient = test_gateway.Gateway.issue(self, scopes=READ)
        with self.server():
            self.assertEqual(self.rpc(transient).status_code, 401)
            self.assertEqual(self.rpc(laptop).status_code, 200)
            self.assertEqual(len(self.rpc(old).json()["result"]["tools"]), 32)
            fresh = self.refresh(first, old).json()
            self.c.cookies.set(SESSION, "fixture")
            manage = AUTH + "/manage"
            page = self.c.get(manage)
            self.assertIn("&lt;移动端&gt;", page.text)
            self.assertIn("实验室电脑", page.text)
            form = {"csrf": re.search('name="csrf" value="([^"]+)', page.text)[1], "revoke": second}
            self.assertEqual(self.c.post(manage, headers=BROWSER, data=form).status_code, 200)
        with self.server():
            self.assertEqual(self.rpc(laptop).status_code, 401)
            self.assertEqual(self.rpc(old).status_code, 401)
            self.assertEqual(self.rpc(fresh).status_code, 200)
            self.assertEqual(self.refresh(first, old).status_code, 400)
        with self.server():
            self.assertEqual(self.rpc(fresh).status_code, 401)
            _, token = self.authorize("临时登录")
            self.active = False
            self.assertEqual(self.rpc(token).status_code, 401)
        with self.server():
            self.assertEqual(self.rpc(token).status_code, 401)

    def test_logout_while_offline_revokes_on_first_restored_request(self):
        with self.server():
            _, token = self.authorize("设备")
        with self.server():
            self.active = False
            self.assertEqual(self.rpc(token).status_code, 401)
        # A later login must not resurrect the old grant.
        with self.server():
            self.assertEqual(self.rpc(token).status_code, 401)

    def test_refresh_before_absolute_expiry_and_not_after(self):
        with self.server():
            cid, token = self.authorize("浏览器")
        start = time.time()
        with patch("time.time", return_value=start + REMEMBER_TTL - 60), self.server():
            self.assertEqual(self.rpc(token).status_code, 401)
            refreshed = self.refresh(cid, token).json()
            self.assertLessEqual(refreshed["expires_in"], 60)
            self.assertEqual(self.rpc(refreshed).status_code, 200)
        with patch("time.time", return_value=start + REMEMBER_TTL + 1), self.server():
            self.assertEqual(self.rpc(refreshed).status_code, 401)
            self.assertNotEqual(self.refresh(cid, refreshed).status_code, 200)

    def test_cloud_callback_removed_invalidates_existing_dynamic_consent(self):
        callback = "https://client.test/cloud"
        with patch.dict(os.environ, HENUBCI_PUBLIC_CLIENTS=json.dumps({"verified": callback})):
            with self.server():
                _, token = self.authorize("云端", target=callback)
            with self.server():
                self.assertEqual(self.rpc(token).status_code, 200)
        with self.server():
            self.assertEqual(self.rpc(token).status_code, 401)

    def test_remember_never_upgrades_queries_or_persists_chat(self):
        with patch.dict(os.environ, MCP_REMOTE_CHAT_SECRET=secrets.token_hex(32)):
            with self.server(ChatProvider):
                cid, read = self.authorize("查询", CHAT, choice="workspace")
                _, chat = self.authorize("限时", CHAT, choice="chat")
                self.assertEqual(chat["scope"], CHAT)
                self.assertEqual(read["scope"], WORKSPACE)
                self.assertEqual(self.rpc(chat).status_code, 200)
            with self.server(ChatProvider):
                self.assertEqual(self.rpc(chat).status_code, 401)
                query = self.refresh(cid, read).json()
                self.assertEqual(query["scope"], WORKSPACE)
                listing = self.rpc(query).json()["result"]["tools"]
                self.assertEqual(len(listing), 32)
                self.assertTrue(all(item["annotations"]["readOnlyHint"] for item in listing))
                for tool in ("prepare_create_task", "decide_operation_in_chat"):
                    self.assertTrue(self.rpc(query, tool).json()["result"]["isError"])
                self.assertNotIn("/api/mcp/remote-grant", self.calls)
                self.assertNotIn("/api/mcp/tasks", self.calls)
