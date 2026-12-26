"""Offline tests for the remote grant exchange and its per-draft selection."""
import asyncio
import json
import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from . import business, chat


class ChatTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, MCP_REMOTE_CHAT_SECRET="a"*64))
        self.site = SimpleNamespace(origin="https://example.test")
        self.chat = chat.Chat()
        self.grant = SimpleNamespace(until=int(time.time()) + 120, cookie="test=mock",
                                     operations={"hash": "draft"}, chat=self.chat)
        self.signature = str(self.grant.until * 1000) + "." + "b"*64
        self.calls = []
        self.pending = {"operationId": "draft", "state": "pending", "action": "create"}
        self.preview = {**self.pending, "chatExecution": True, "preview": {"title": "示例"},
                        "chatConfirmation": "请单独回复"}
        self.done = {**self.pending, "state": "done", "result": {"taskId": 2}}

    async def test_binding_uses_original_expiry_and_cookie_once(self):
        def exchange(request):
            self.calls.append(request.url.path)
            self.assertEqual(request.headers["cookie"], self.grant.cookie)
            self.assertEqual(request.headers["origin"], self.site.origin)
            self.assertEqual(request.headers["x-henubci-gateway-key"], "a"*64)
            self.assertEqual(json.loads(request.content), {
                "memberId": 1, "client": self.chat.client, "expires": self.grant.until*1000})
            return httpx.Response(200, json={"data": {"memberId": 1, "grant": self.signature}})
        self.site.transport = httpx.MockTransport(exchange)
        for _ in range(2):
            await self.chat.bind(self.site, self.grant, 1, lambda: True)
        self.assertEqual(self.chat.signature, self.signature)
        self.assertEqual(self.calls, ["/api/mcp/remote-grant"])

    async def test_timeout_never_retries_or_mints_a_grant(self):
        def timeout(request):
            self.calls.append(request.url.path)
            raise httpx.ReadTimeout("fixture")
        self.site.transport = httpx.MockTransport(timeout)
        with self.assertRaises(httpx.ReadTimeout):
            await self.chat.bind(self.site, self.grant, 1, lambda: True)
        self.assertFalse(self.chat.signature)
        self.assertEqual(self.calls, ["/api/mcp/remote-grant"])

    async def test_binding_fails_closed(self):
        for res in (httpx.Response(403), httpx.Response(200, content=b"<html>"),
                    httpx.Response(200, json={"data": None}),
                    httpx.Response(200, json={"data": {"memberId": 2, "grant": self.signature}}),
                    httpx.Response(200, json={"data": {"memberId": True, "grant": self.signature}}),
                    httpx.Response(200, json={"data": {"memberId": 1, "grant": "9."+"c"*64}}),
                    httpx.Response(200, json={"data": {"memberId": 1, "grant": self.signature},
                                              "padding": "x"*4096})):
            self.site.transport = httpx.MockTransport(lambda _: res)
            with self.assertRaises(ValueError):
                await self.chat.bind(self.site, self.grant, 1, lambda: True)
            self.assertFalse(self.chat.signature)

    async def test_revocation_during_exchange_and_invalid_lifetimes(self):
        self.site.transport = httpx.MockTransport(lambda _: httpx.Response(
            200, json={"data": {"memberId": 1, "grant": self.signature}}))
        valid = iter([True, False])
        with self.assertRaises(ValueError):
            await self.chat.bind(self.site, self.grant, 1, lambda: next(valid))
        for lifetime in (-1, 901):
            self.grant.until = int(time.time()) + lifetime
            with self.assertRaises(ValueError):
                await self.chat.bind(self.site, self.grant, 1, lambda: True)
        self.assertFalse(self.chat.signature)

    def select(self):
        self.chat.signature = self.signature
        self.chat.tickets["draft"] = (self.chat.client, "sample", 1)
        self.chat.current = "draft"

    async def invoke(self, name, *results, **args):
        responses = iter(results)
        async def dispatch(site, grant, member, valid, method, values, state):
            self.calls.append(method)
            self.assertTrue(valid())
            return dict(next(responses))
        return await chat.run(dispatch, self.site, self.grant, 1, lambda: True, name,
                              {"operation_id": "draft", **args})

    async def test_missing_preview_or_wrong_grant_cannot_select(self):
        missing = await self.invoke(chat.PREVIEW, self.preview)
        self.assertEqual(missing["state"], "unverified")
        self.assertIsNone(self.chat.current)
        self.select()
        self.assertEqual((await self.invoke(chat.PREVIEW, self.pending))["state"], "unverified")
        self.assertIsNone(self.chat.current)
        with self.assertRaises(ValueError):
            await self.invoke(chat.DECIDE, operation_id="other", decision="accept")

    async def test_status_conflict_or_incomplete_result_never_claims_success(self):
        for reply, checked in ((self.done, self.pending),
                               (self.done, {**self.done, "result": {"taskId": 3}}),
                               ({**self.done, "result": {"taskId": True}},)*2,
                               ({**self.done, "result": None},)*2,
                               ({**self.pending, "state": "declined", "result": {}},)*2):
            self.select()
            out = await self.invoke(chat.DECIDE, reply, checked, decision="accept")
            self.assertEqual(out["state"], "unverified")
            self.assertFalse(out.get("executed"))
            self.assertIsNone(self.chat.current)

    async def test_wrong_action_id_or_contradictory_state_is_not_a_receipt(self):
        for invalid in ({**self.done, "operationId": "other"},
                        {**self.done, "action": "edit"},
                        {**self.done, "state": "expired"},
                        {**self.done, "state": "pending"},
                        {**self.done, "state": "unknown"}):
            self.select()
            result = await self.invoke(chat.DECIDE, self.done, invalid, decision="accept")
            self.assertEqual(result, chat.unknown("draft"))
            self.assertIsNone(self.chat.current)
            self.assertEqual(await self.invoke(chat.STATUS, invalid), result)

    async def test_revoked_while_waiting_for_lock_and_expired_cached_grant(self):
        self.select()
        valid = True
        async def must_not_dispatch(*_):
            self.fail("invalid authorization was sent upstream")
        args = {"operation_id": "draft", "decision": "accept"}
        async with self.chat.lock:
            decide = asyncio.create_task(chat.run(must_not_dispatch, self.site, self.grant,
                                                  1, lambda: valid, chat.DECIDE, args))
            await asyncio.sleep(0)
            valid = False
        with self.assertRaises(ValueError):
            await decide
        self.grant.until = int(time.time()) - 1
        with self.assertRaises(ValueError):
            await chat.run(must_not_dispatch, self.site, self.grant, 1, lambda: True, chat.DECIDE, args)

    async def test_decision_queued_before_new_preview_cannot_confirm_it(self):
        self.select()
        entered, release = asyncio.Event(), asyncio.Event()

        async def view(*_):
            entered.set()
            await release.wait()
            return self.preview

        first = asyncio.create_task(chat.run(view, self.site, self.grant, 1, lambda: True,
                                             chat.PREVIEW, {"operation_id": "draft"}))
        await entered.wait()
        queued = asyncio.create_task(self.invoke(chat.DECIDE, self.pending, decision="accept"))
        await asyncio.sleep(0)
        release.set()
        self.assertTrue((await first)["chatExecution"])
        self.assertFalse((await queued)["executed"])
        self.assertEqual(self.calls, [chat.STATUS])
        fresh = await self.invoke(chat.DECIDE, self.done, self.done, decision="accept")
        self.assertTrue(fresh["executed"])

    async def test_cancel_timeout_replay_and_preview(self):
        for reason in ("chat_cancelled", "wait_timeout"):
            self.select()
            if reason == "chat_cancelled":
                result = await self.invoke(chat.DECIDE, {**self.pending, "chatDecision": "cancel"},
                                           self.pending, decision="cancel")
            else:
                result = await self.invoke(chat.WAIT, self.pending, seconds=0)
            self.assertEqual(result["reason"], reason)
            replay = await self.invoke(chat.DECIDE, self.pending, decision="accept")
            self.assertEqual(self.calls[-1], chat.STATUS)
            self.assertFalse(replay["executed"])
            self.assertEqual(replay["reason"], reason)
            await self.invoke(chat.PREVIEW, self.preview)
            done = await self.invoke(chat.DECIDE, self.done, self.done, decision="accept")
            self.assertTrue(done["executed"])
            self.assertFalse(self.chat.paused)

    async def test_original_wait_does_not_supersede_new_preview(self):
        self.select()
        entered, finish = asyncio.Event(), asyncio.Event()
        async def sleep(_):
            entered.set()
            await finish.wait()
        with patch.object(chat.asyncio, "sleep", sleep):
            waiter = asyncio.create_task(self.invoke(chat.WAIT, self.pending, seconds=1))
            await entered.wait()
            await self.invoke(chat.PREVIEW, self.preview)
            finish.set()
            result = await waiter
        self.assertFalse(result.get("timedOut"))
        self.assertEqual(self.chat.current, "draft")


class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    """Exercise the actual worker bridge. The only transport is a synthetic site."""

    def setUp(self):
        self.site = SimpleNamespace(origin="https://example.test",
                                    transport=httpx.MockTransport(self.respond))
        until = int(time.time()) + 120
        delegation = chat.Chat(signature=f"{until * 1000}." + "a" * 64)
        self.grant = SimpleNamespace(scope="personal:read workspace:read tasks:chat",
                                     cookie="sample", until=until, operations={}, chat=delegation)
        self.calls, self.rows = [], {}
        self.failure = None

    def respond(self, request):
        body = json.loads(request.content)
        method = body.get("method", "decision")
        key = body["id"]
        self.calls.append((method, key))
        if method == "prepare":
            self.rows[key] = {"operationId": key, "state": "pending", "action": "create"}
        row = self.rows[key]
        data = dict(row)
        if method in ("prepare", "preview") and row["state"] == "pending":
            data.update(preview={"task": {"title": "测试", "description": "说明"}})
            if method == "prepare":
                data.update(chatTicket="f" * 64, chatExpiresAt="2099-01-01T00:00:00Z")
        elif method == "decision":
            if self.failure == "before":
                self.failure = None
                raise httpx.ConnectError("offline")
            if body["choice"] == "cancel":
                data["chatDecision"] = "cancel"
            else:
                self.assertEqual(row["state"], "pending")
                if body["choice"] == "accept":
                    row.update(state="done", result={"taskId": 7, "channel": "chat"})
                else:
                    row.update(state="declined", result={"declined": True, "channel": "chat"})
                data = row
        if self.failure == method:
            self.failure = None
            raise httpx.ReadTimeout("lost response")
        return httpx.Response(200, json={"data": data})

    async def call(self, name, **args):
        return await business.run(self.site, self.grant, 1, lambda: True, name, args)

    async def create(self, title="测试", **more):
        return await self.call(chat.CREATE, title=title, description="说明", member_ids=[2], **more)

    async def decide(self, key, decision="accept"):
        return await self.call(chat.DECIDE, operation_id=key, decision=decision)

    async def test_concurrent_creation_and_confirmation_share_a_single_request(self):
        first, second = await asyncio.gather(self.create(), self.create())
        key = first["operationId"]
        self.assertEqual(first["operationId"], second["operationId"])
        self.assertTrue(first["chatExecution"] and second["chatExecution"])
        a, b = await asyncio.gather(self.decide(key), self.decide(key))
        self.assertEqual(a["result"], b["result"])
        self.assertTrue(a["executed"] and b["executed"])
        self.assertEqual((await self.create())["state"], "done")
        self.assertEqual(self.calls, [(m, key) for m in
                                      ("prepare", "preview", "decision", "status", "status", "status")])

    async def test_paused_and_displaced_drafts_do_not_resume_on_prepare_replay(self):
        old = (await self.create("A"))["operationId"]
        key = (await self.create("B"))["operationId"]
        self.assertFalse((await self.create("A"))["chatExecution"])
        self.assertFalse((await self.decide(old))["executed"])
        self.assertNotIn(("decision", old), self.calls)
        self.assertEqual(self.grant.chat.current, key)
        await self.decide(key, "cancel")
        again = await self.create("B")
        self.assertFalse(again["chatExecution"])
        self.assertEqual(again["reason"], "chat_cancelled")
        self.assertFalse((await self.decide(key))["executed"])
        self.assertEqual(self.calls.count(("decision", key)), 1)
        await self.call(chat.PREVIEW, operation_id=key)
        self.assertEqual((await self.decide(key, "decline"))["state"], "declined")

    async def test_no_duplicate_after_transport_errors(self):
        for failure, expected in (("before", "pending"), ("decision", "done"), ("status", "done")):
            with self.subTest(failure=failure):
                key = (await self.create(failure))["operationId"]
                self.failure = failure
                result = await self.decide(key)
                self.assertEqual(result["state"], "unverified")
                self.assertEqual(result["operationId"], key)
                self.assertFalse(result["chatExecution"])
                self.assertNotIn("chatConfirmation", result)
                self.assertEqual((await self.decide(key))["state"], expected)
                self.assertEqual((await self.create(failure))["state"], expected)
                self.assertEqual(self.calls.count(("decision", key)), 1)
                self.assertEqual(self.calls.count(("prepare", key)), 1)

    async def test_lost_prepare_cannot_mint_another_ticket(self):
        self.failure = "prepare"
        lost = await self.create()
        self.assertEqual(lost["state"], "unverified")
        key = lost["operationId"]
        result = await self.create()
        self.assertEqual(result["operationId"], key)
        self.assertFalse(result["chatExecution"])
        self.assertIn("不要重发", result["notice"])
        self.assertFalse((await self.decide(key))["executed"])
        self.assertEqual(self.calls, [(m, key) for m in ("prepare", "status", "status")])

    async def test_failed_decision_requires_status_before_any_new_preview(self):
        key = (await self.create())["operationId"]
        self.failure = "before"
        self.assertEqual((await self.decide(key))["state"], "unverified")
        attempted_preview = await self.call(chat.PREVIEW, operation_id=key)
        self.assertFalse(attempted_preview["chatExecution"])
        self.assertEqual(self.calls[-1], ("status", key))
        self.assertFalse((await self.decide(key))["executed"])
        self.assertEqual(self.calls.count(("decision", key)), 1)
        preview = await self.call(chat.PREVIEW, operation_id=key)
        self.assertTrue(preview["chatExecution"])

    async def test_local_validation_never_allocates_a_phantom_receipt(self):
        for _ in range(2):
            self.assertEqual((await self.create(deadline="稍后"))["state"], "needs_input")
            incomplete = await self.call(chat.CREATE, title="无成员", description="说明")
            self.assertEqual(incomplete["state"], "needs_input")
        self.assertFalse(self.grant.operations)
        self.assertFalse(self.calls)

    async def test_normalization_preserves_the_original_assignment_and_operation(self):
        from henubci_mcp.tasks.operations import Assignment
        item = Assignment(member_id=2, description="分工")
        first = await self.create(assignments=[item])
        again = await self.create(assignments=[item.model_dump()])
        self.assertEqual(first["operationId"], again["operationId"])
        self.assertTrue(again["chatExecution"])
        self.assertEqual(item.description, "分工")
