"""Local trial checks. ASGI and website traffic stay entirely in memory."""
import base64
import hashlib
import json
import os
import re
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from starlette.testclient import TestClient

from . import gateway, trial
from .app import SESSION

HOST = "trial.henubci.test:36443"
ORIGIN = "https://" + HOST
BROWSER = {"origin": ORIGIN}
ENV = {"DEV3_TRIAL": "1", "PUBLIC_HOST": HOST}
TARGET = "http://127.0.0.1:55117/callback"
MANAGE = gateway.AUTH + "/manage"
START, END, STATE = ("/__trial/" + action for action in ("start", "end", "state"))
COURSE = dict(title="模拟课-demo101", location="模拟教室", start="08:00", finish="08:45")


class TrialClock(unittest.TestCase):
    def test_boundaries_and_abort(self):
        with patch.object(trial, "time") as clock:
            clock.monotonic.return_value = 100
            clock.time.return_value = 1000
            run = trial.Run("Codex")
            self.assertEqual(run.result("finish", 0)["state"], "unverified")
            run.query_ms = 15000
            clock.monotonic.return_value = 130
            self.assertEqual(run.result("finish", 0)["state"], "within_limit")
            self.assertEqual(run.result("finish", 30001)["state"], "over_limit")
            clock.monotonic.return_value += 0.0001
            self.assertEqual(run.result("finish", 100)["state"], "over_limit")
            self.assertEqual(run.result("abort", 100)["state"], "aborted")

    def test_suspension_and_wall_clock_rollback(self):
        with patch.object(trial, "time") as clock:
            clock.monotonic.return_value, clock.time.return_value = 100, 1000
            run = trial.Run("Codex")
            run.query_ms = 1000
            clock.monotonic.return_value, clock.time.return_value = 102, 1031
            self.assertEqual(run.result("finish", 2100)["state"], "over_limit")
            clock.monotonic.return_value, clock.time.return_value = 131, 999
            self.assertEqual(run.result("finish", 2100)["state"], "over_limit")

    def test_query_after_finish_and_slow_auth_check(self):
        run = trial.Run("Codex")
        run.query_ms = 30001
        self.assertEqual(run.result("finish", 30000, 30000)["state"], "unverified")
        run.query_ms = 29999
        with patch.object(run, "elapsed", return_value=31500):
            self.assertEqual(run.result("finish", 30000, 30000)["state"], "within_limit")

    def test_invalid_or_incomplete_replies_do_not_count(self):
        run = trial.Run("DSH")
        clients = {"DSH"}
        envelope = {"id": 1, "jsonrpc": "2.0"}
        call = json.dumps(dict(envelope, method="tools/call", params={"name": "get_today_courses"}))
        data = {"timezone": "Asia/Shanghai", "courses": [COURSE]}
        result = {"structuredContent": data}
        reply = dict(envelope, result=result)
        run.observe(clients, call, b"not json")
        for change in ({"id": 9}, {"id": True}, {"id": 1.0}, {"error": {}}, {"jsonrpc": "1.0"},
                       {"result": dict(result, isError=True)}, {"result": {}}, {"result": None}):
            with self.subTest(change=change):
                probe = trial.Run("DSH")
                probe.observe(clients, call, json.dumps(reply | change))
                self.assertIsNone(probe.query_ms)
        for change in ({"error": "failed"}, {"timezone": "UTC"}, {"courses": []},
                       {"courses": [COURSE, COURSE]}, {"courses": [dict(COURSE, title="模拟课-demo102")]},
                       {"courses": [dict(COURSE, location="other")]}):
            run.observe(clients, call, json.dumps(dict(envelope, result={"structuredContent": data | change})))
            self.assertIsNone(run.query_ms)
        with patch.object(run, "elapsed", side_effect=[17, 29]):
            for _ in range(2):
                run.observe(clients, call, json.dumps(reply))
            self.assertEqual(run.query_ms, 17)

    def test_failed_initialization_is_not_client_evidence(self):
        run = trial.Run("Codex")
        clients = set()
        base = {"id": 1, "jsonrpc": "2.0"}
        call = dict(base, method="initialize", params={"clientInfo": {"name": "codex-cli", "version": "1"}})
        for info in (None, {}, "invalid"):
            run.observe(clients, json.dumps(call), json.dumps(dict(base, result={"serverInfo": info})))
            self.assertNotIn("Codex", clients)

    def test_factory_denies_non_fixture_options(self):
        for change in ({"DEV3_TRIAL": "0"}, {"PUBLIC_HOST": "public.invalid"},
                       {"PUBLIC_HOST": "127.0.0.1:36444"}, {"PUBLIC_HOST": "0.0.0.0:36443"},
                       {"PUBLIC_HOST": "localhost:36443"}, {"PUBLIC_HOST": "127.0.0.1:36443.example.org"},
                       {"MCP_OAUTH_STORE": "fixture"}, {"HENUBCI_PUBLIC_CLIENTS": "{}"},
                       {"MCP_GATEWAY_CHAT": "1"}, {"MCP_GATEWAY_DRAFTS": "1"},
                       {"MCP_TASK_WRITES": "1"}, {"MCP_CHAT_CREATE": "1"}):
            with self.subTest(change=change), patch.dict(os.environ, ENV | change, clear=True):
                with self.assertRaises(ValueError):
                    trial.factory()


class TrialSession(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ENV, clear=True))
        self.enterContext(patch.object(trial.claude.Site, "request", self.request))
        self.client = self.enterContext(TestClient(trial.factory(), base_url=ORIGIN))
        self.client.cookies.set(SESSION, "fixture")

    async def request(self, cookie, path, *, params=None):
        if path == "/api/auth/get-session":
            # Two sessions for the same member must still have separate clocks.
            return {"user": {"id": "member", "name": "模拟成员"}}
        self.assertEqual(path, "/api/my/workbench")
        if params["section"] == "courses":
            return {"data": {"day": "2026-01-01", "courses": 1, "rows": [COURSE]}}
        self.assertEqual(params["section"], "summary")
        return {"data": {"todo": 0, "memberId": 1}}

    def start(self, client="DSH"):
        response = self.client.post(START, json={"client": client}, headers=BROWSER)
        self.assertEqual(response.status_code, 200)
        return response.json()["id"]

    def end(self, run, action="finish", status=200):
        response = self.client.post(END, headers=BROWSER, json=dict(id=run, action=action, browserMs=10))
        self.assertEqual(response.status_code, status)
        if status == 200:
            outcome = response.json()
            self.assertEqual(set(outcome), {"client", "attempt", "elapsedMs", "queryMs", "state", "source"})
            self.assertEqual(outcome["source"], "local_fixture")
            return outcome

    def csrf(self, path):
        page = self.client.get(path)
        self.assertEqual(page.status_code, 200)
        return re.search('name="csrf" value="([^"]+)', page.text)[1]

    def pat(self, csrf=None):
        form = dict(csrf=csrf or self.csrf(MANAGE), create_pat="yes", level="read", minutes="15")
        page = self.client.post(MANAGE, data=form, headers=BROWSER)
        self.assertEqual(page.status_code, 200)
        return re.search("<code>([^<]+)", page.text)[1]

    def rpc(self, token, name=None, status=200):
        if name:
            method = "initialize"
            params = dict(protocolVersion="2025-06-18", capabilities={}, clientInfo=dict(name=name, version="1"))
        else:
            method = "tools/call"
            params = dict(name="get_today_courses", arguments={})
        response = self.client.post(gateway.RESOURCE, json=dict(jsonrpc="2.0", method=method, id=1, params=params),
                                    headers={"authorization": "Bearer " + token,
                                             "accept": "application/json, text/event-stream"})
        self.assertEqual(response.status_code, status)
        if status == 200:
            result = response.json()["result"]
            if name:
                self.assertIn("serverInfo", result)
            else:
                self.assertEqual(result["structuredContent"]["courses"], [COURSE])

    def test_timer_rechecks_membership_without_fetching_personal_profile(self):
        with patch.object(trial.claude.Site, "identity", side_effect=AssertionError):
            run = self.start()
            with patch.object(trial.claude.Site, "active", return_value=False):
                self.assertEqual(self.client.get(STATE).status_code, 401)
                self.end(run, status=401)
            self.assertEqual(self.end(run)["state"], "unverified")

    def test_login_csp_and_availability(self):
        self.client.cookies.clear()
        response = self.client.get("/__trial", follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["location"], "/login?next=/__trial")
        self.assertEqual(self.client.get(STATE).status_code, 401)
        self.client.cookies.set(SESSION, "fixture")
        page = self.client.get("/__trial")
        self.assertEqual(page.status_code, 200)
        self.assertIn("no-store", page.headers["cache-control"])
        csp = page.headers["content-security-policy"]
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertNotIn("TRIAL_NONCE", page.text)
        self.assertNotEqual(csp, self.client.get("/__trial").headers["content-security-policy"])
        with patch.object(trial.claude.Site, "active", side_effect=TimeoutError):
            self.assertEqual(self.client.get(STATE).status_code, 503)
        self.assertEqual(self.client.get(gateway.PRM + gateway.RESOURCE).json()["scopes_supported"], [gateway.READ])

    def test_browser_boundary_and_validation(self):
        for headers in ({}, {"origin": "https://other.invalid"}, BROWSER | {"host": "other.invalid"},
                        BROWSER | {"authorization": "Bearer invalid"}, BROWSER | {"content-type": "text/plain"}):
            self.assertEqual(self.client.post(START, json={"client": "Codex"}, headers=headers).status_code, 403)
        self.assertEqual(self.client.get(STATE + "?client=Codex").status_code, 403)
        self.assertEqual(self.client.get(START).status_code, 405)
        self.assertEqual(self.client.get("/__trial/other").status_code, 404)
        self.assertEqual(self.client.post(START, headers=BROWSER, json={"client": "a"*513}).status_code, 413)
        for payload in ([], {"client": "other"}, {"client": "Codex", "extra": 1}):
            self.assertEqual(self.client.post(START, headers=BROWSER, json=payload).status_code, 400)
        run = self.start()
        for value in (-1, False, 1.0, "1", 86400001):
            body = dict(id=run, action="finish", browserMs=value)
            self.assertEqual(self.client.post(END, headers=BROWSER, json=body).status_code, 400)
        self.assertEqual(self.end(run)["state"], "unverified")

    def test_duplicate_stale_and_cross_session_end(self):
        first = self.start()
        self.assertEqual(self.client.post(START, json={"client": "Codex"}, headers=BROWSER).status_code, 409)
        self.client.cookies.set(SESSION, "second")
        self.assertEqual(self.client.get(STATE).json(), {})
        second = self.start()
        self.end(first, status=409)
        self.assertEqual(self.end(second, "abort")["state"], "aborted")
        self.client.cookies.set(SESSION, "fixture")
        self.assertEqual(self.client.get(STATE).json()["id"], first)
        self.end(first)
        self.end(first, status=409)

    def test_expired_run_can_restart(self):
        old = self.start()
        with patch.object(trial.Run, "elapsed", return_value=trial.TTL * 1000 + 1):
            state = self.client.get(STATE).json()
            self.assertNotIn("id", state)
            self.assertEqual(state["history"][0]["state"], "expired")
        current = self.start()
        self.end(old, status=409)
        self.assertEqual(self.end(current)["attempt"], 2)

    def test_query_finished_during_membership_check_does_not_count(self):
        run = self.start("Codex")
        original = trial.TrialProvider.current
        observed = []

        def current(provider, cookie):
            clock = original(provider, cookie)
            if clock and not observed:
                observed.append(clock)
            return clock

        async def active(cookie):
            observed[0].query_ms = 0
            return True

        with patch.object(trial.TrialProvider, "current", current), \
                patch.object(trial.claude.Site, "active", side_effect=active):
            result = self.end(run)
        self.assertEqual(result["state"], "unverified")
        self.assertIsNone(result["queryMs"])

    def test_history_survives_reload_without_sharing_or_reusing_ids(self):
        first = self.end(self.start("Codex"), "abort")
        second = self.end(self.start("DSH"))
        active = self.start("Codex")
        state = self.client.get(STATE).json()
        self.assertEqual(state["id"], active)
        self.assertEqual(state["history"], [first, second])
        self.assertEqual(state["attempt"], 2)
        third = self.end(active)
        self.assertEqual(self.client.get(STATE).json(), {"history": [first, second, third]})
        self.client.cookies.set(SESSION, "another")
        self.assertEqual(self.client.get(STATE).json(), {})
        self.assertEqual(self.end(self.start("Codex"))["attempt"], 1)
        self.client.cookies.set(SESSION, "fixture")
        self.assertEqual(self.client.get(STATE).json(), {"history": [first, second, third]})

    def test_bounded_history_preserves_first_and_latest_attempts(self):
        for i in range(trial.MAX_RESULTS + 3):
            result = self.end(self.start("Codex"))
            self.assertEqual(result["attempt"], i + 1)
        rows = self.client.get(STATE).json()["history"]
        self.assertEqual(len(rows), trial.MAX_RESULTS)
        self.assertEqual(rows[0]["attempt"], 1)
        self.assertEqual(rows[-1], result)

    def test_loopback_rc2_log_is_scoped_and_anonymous(self):
        with patch("builtins.print") as log:
            self.end(self.start())
            log.assert_not_called()
            for host in ("127.0.0.1:35443", "127.0.0.1:36443"):
                origin = "https://" + host
                with patch.dict(os.environ, PUBLIC_HOST=host), TestClient(trial.factory(), base_url=origin) as c:
                    c.cookies.set(SESSION, "fixture")
                    headers = {"origin": origin}
                    start = c.post(START, json={"client": "Codex"}, headers=headers).json()
                    body = dict(id=start["id"], action="abort", browserMs=42)
                    result = c.post(END, headers=headers, json=body).json()
                    self.assertEqual(result["state"], "aborted")
                    self.assertEqual(c.post(END, headers=headers, json=body).status_code, 409)
                    if host.endswith(":35443"):
                        log.assert_not_called()
            self.assertEqual(log.call_count, 2)
            for call, event in zip(log.call_args_list, ("start", "end")):
                prefix, raw = call.args
                self.assertEqual(prefix, "RC2_TRIAL")
                self.assertEqual(json.loads(raw), dict(receipt=start["receipt"], event=event, client="Codex", attempt=1,
                    state="running" if event == "start" else "aborted", queryMs=None,
                    elapsedMs=0 if event == "start" else result["elapsedMs"]))

    def test_rc2_journal_retries_and_second_attempt(self):
        origin = "https://" + trial.RC2_HOST
        self.enterContext(patch.dict(os.environ, PUBLIC_HOST=trial.RC2_HOST, RC2_TRIAL_JOURNAL="1"))
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        path = trial.Path(tmp) / "events.jsonl"
        self.enterContext(patch.object(trial, "JOURNAL", path))
        self.enterContext(patch("builtins.print", side_effect=BrokenPipeError))
        c = self.enterContext(TestClient(trial.factory(), base_url=origin, headers={"origin": origin}))
        c.cookies.set(SESSION, "fixture")
        with patch.object(trial, "JOURNAL", trial.Path(tmp)):
            self.assertEqual(c.post(START, json={"client":"Codex"}).status_code, 503)
        self.assertNotIn("id", c.get(STATE).json())
        for attempt, action in enumerate(("abort", "finish"), 1):
            start = c.post(START, json={"client":"Codex"}).json()
            body = dict(id=start["id"], action=action, browserMs=17000)
            with patch.object(trial, "JOURNAL", trial.Path(tmp)):
                self.assertEqual(c.post(END, json=body).status_code, 503)
            self.assertEqual(c.get(STATE).json()["receipt"], start["receipt"])
            result = c.post(END, json=body).json()
            self.assertEqual(c.post(END, json=body).status_code, 409)
            self.assertEqual(result, c.get(STATE).json()["history"][-1])
            self.assertEqual(result["attempt"], attempt)
            self.assertEqual(result["receipt"], start["receipt"])
            self.assertNotIn(start["id"], path.read_text())
        rows = list(map(json.loads, path.read_text().splitlines()))
        self.assertEqual([r["event"] for r in rows], ["start","end"] * 2)
        self.assertEqual(len({r["receipt"] for r in rows}), 2)
        self.assertEqual(rows[-1]["state"], "unverified")
        self.assertEqual(rows[-1]["elapsedMs"], 17000)

    def test_capacity_recovers_after_expiration(self):
        for index in range(64):
            self.client.cookies.set(SESSION, f"fixture{index}")
            self.start()
        self.client.cookies.set(SESSION, "new")
        self.assertEqual(self.client.post(START, json={"client": "DSH"}, headers=BROWSER).status_code, 429)
        with patch.object(trial.Run, "elapsed", return_value=(trial.TTL + 1) * 1000):
            current = self.start()
        self.end(current)

    def test_pat_new_authorization_and_revocation(self):
        run = self.start()
        token = self.pat()
        self.rpc(token, "@deepseek-ai/dsh-mcp-client")
        self.rpc(token)
        self.assertIsNotNone(self.end(run)["queryMs"])
        next_run = self.start()
        self.rpc(token, "dsh")
        self.rpc(token)
        self.assertIsNone(self.end(next_run)["queryMs"])
        self.client.post(MANAGE, headers=BROWSER, data={"csrf": self.csrf(MANAGE), "revoke_all": "yes"})
        self.rpc(token, status=401)

    def test_pat_pending_form_and_mixed_clients(self):
        old_csrf = self.csrf(MANAGE)
        run = self.start()
        old = self.pat(old_csrf)
        self.rpc(old, "dsh")
        self.rpc(old)
        first, second = self.pat(), self.pat()
        self.rpc(first, "dsh")
        self.rpc(second)
        self.rpc(first, "codex-cli")
        self.rpc(first)
        self.assertEqual(self.end(run)["state"], "unverified")

    def test_oauth_requires_authorization_started_in_this_run(self):
        verifier = "t" * 48
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        cid = self.client.post(gateway.AUTH + "/register", json={"redirect_uris": [TARGET]}).json()["client_id"]
        params = dict(client_id=cid, response_type="code", state="sim", redirect_uri=TARGET,
                      resource=ORIGIN + gateway.RESOURCE, code_challenge=challenge, code_challenge_method="S256")
        for fresh in (False, True):
            with self.subTest(fresh=fresh):
                if fresh:
                    run = self.start("反重力")
                page = self.client.get(gateway.AUTH + "/authorize", params=params, follow_redirects=False)
                self.assertEqual(page.status_code, 303)
                if not fresh:
                    run = self.start("反重力")
                csrf = self.csrf(gateway.AUTH + "/consent")
                accepted = self.client.post(gateway.AUTH + "/consent", headers=BROWSER,
                                            data={"csrf": csrf, "choice": "read"}, follow_redirects=False)
                code = parse_qs(urlsplit(accepted.headers["location"]).query)["code"][0]
                form = dict(code_verifier=verifier, grant_type="authorization_code", code=code,
                            redirect_uri=TARGET, resource=ORIGIN + gateway.RESOURCE, client_id=cid)
                result = self.client.post(gateway.AUTH + "/token", data=form).json()
                self.rpc(result["access_token"], "antigravity-mcp-client")
                self.rpc(result["access_token"])
                self.assertEqual(self.end(run)["queryMs"] is not None, fresh)
        # A refresh within a new round must keep the original grant's identity.
        next_run = self.start("反重力")
        refresh = dict(grant_type="refresh_token", refresh_token=result["refresh_token"],
                       resource=ORIGIN + gateway.RESOURCE, client_id=cid)
        new_token = self.client.post(gateway.AUTH + "/token", data=refresh).json()["access_token"]
        self.rpc(new_token, "antigravity-mcp-client")
        self.rpc(new_token)
        self.assertIsNone(self.end(next_run)["queryMs"])
