"""Offline host capability and interrupted confirmation regression tests."""
import json
import stat
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from mcp.shared.exceptions import McpError
from mcp.types import ErrorData

from henubci_mcp.tasks import interactive as forms


class HandoffTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tools = {}
        def expose(**options):
            def add(fn):
                self.tools[fn.__name__] = fn
                return fn
            return add
        self.bridge = Mock(side_effect=AssertionError("unexpected business request"))
        forms.register_interactive(NS(tool=expose), self.bridge)
        self.key = str(uuid4())

    def host(self, caps):
        params = NS(capabilities=NS(elicitation=caps))
        return NS(session=NS(client_params=params), elicit=AsyncMock())

    async def ask(self, ctx):
        reply = await self.tools["request_task_confirmation"](operation_id=self.key, ctx=ctx)
        return reply["result"]

    def assert_original(self, reply, reason):
        self.assertEqual(reply["reason"], reason)
        self.assertEqual(reply["operationId"], self.key)
        self.assertEqual(reply["terminal"], {
            "review": "./launchers/henubci.command decide " + self.key,
            "reject": "./launchers/henubci.command decline " + self.key,
        })
        self.assertNotIn("receipt", reply)
        self.assertNotIn("state", reply)

    async def test_absent_or_url_only_does_not_pair(self):
        for caps in (None, NS(url={}, form=None)):
            ctx = self.host(caps)
            with patch.object(forms.asyncio, "open_unix_connection") as connect:
                pair = await self.tools["pair_confirmation_client"](ctx)
                self.assertEqual(pair["result"]["reason"], "form_unavailable")
                self.assert_original(await self.ask(ctx), "form_unavailable")
                connect.assert_not_called()
            ctx.elicit.assert_not_awaited()
        self.bridge.assert_not_called()

    async def test_forms_advertised_but_not_paired(self):
        for caps in (NS(), NS(form={}, url={})):
            ctx = self.host(caps)
            with patch.object(forms.os, "lstat", side_effect=FileNotFoundError):
                pair = await self.tools["pair_confirmation_client"](ctx)
            self.assertEqual(pair["result"]["reason"], "pair_not_started")
            self.assert_original(await self.ask(ctx), "not_paired")
            ctx.elicit.assert_not_awaited()

    async def test_no_operation_commands_for_non_draft_tools(self):
        ctx = self.host(None)
        for tool, kwargs in (("request_attachment_cleanup", {"file_id": self.key}),
                             ("request_attachment_upload", {}), ("request_henu_sync", {})):
            out = (await self.tools[tool](ctx=ctx, **kwargs))["result"]
            self.assertNotIn("terminal", out)
            self.assertNotIn("operationId", out)
        for value in (self.key + "\n", self.key + " --help", "invalid"):
            self.assertNotIn("terminal", forms.handoff("reason", "notice", value))

    async def pair(self, ctx, *packets):
        def packet(obj):
            return json.dumps(obj).encode() + b"\n"
        reader = NS(at_eof=lambda: False, readline=AsyncMock(side_effect=[packet(p) for p in (
            dict(compare="abcd12345678", origin="http://127.0.0.1", memberId=1), *packets)]))
        writer = Mock(drain=AsyncMock(), is_closing=Mock(return_value=False))
        info = NS(st_uid=forms.os.getuid(), st_mode=stat.S_IFSOCK | 0o600)
        with patch.object(forms.os, "lstat", return_value=info), patch.object(
            forms.asyncio, "open_unix_connection", return_value=(reader, writer)
        ):
            result = (await self.tools["pair_confirmation_client"](ctx))["result"]
        self.assertNotIn("abcd12345678", str(result))
        return result, writer

    async def test_auto_cancelled_pair_is_not_a_business_refusal(self):
        ctx = self.host(NS(form={}))
        ctx.elicit.return_value = NS(action="cancel")
        result, writer = await self.pair(ctx)
        self.assertFalse(result["paired"])
        self.assertEqual(result["reason"], "pair_incomplete")
        writer.write.assert_not_called()
        writer.close.assert_called_once()
        self.assert_original(await self.ask(ctx), "not_paired")

    async def test_status_disconnect_only_changes_own_channel(self):
        ctx, other = self.host(NS(form={})), self.host(NS(form={}))
        ctx.elicit.return_value = NS(action="accept", data=NS(trusted=True))
        _, writer = await self.pair(ctx, dict(paired=True))
        status = self.tools["get_confirmation_status"]
        leave = self.tools["disconnect_confirmation_client"]
        result = (await status(ctx))["result"]
        self.assertTrue(result["formSupported"] and result["paired"])
        self.assertTrue(0 < result["validSeconds"] <= 900)
        self.assertNotIn("abcd12345678", str(result))
        self.assertFalse((await status(other))["result"]["paired"])
        self.assertFalse((await leave(other))["result"]["disconnected"])
        writer.close.assert_not_called()
        self.assertTrue((await leave(ctx))["result"]["disconnected"])
        self.assertFalse((await status(ctx))["result"]["paired"])
        writer.close.assert_called_once()
        self.bridge.assert_not_called()

    async def test_disconnect_during_form_and_wrong_receipt(self):
        ctx = self.host(NS(form={}))
        ctx.elicit.return_value = NS(action="accept", data=NS(trusted=True))
        view = dict(action="create", operationId=self.key, origin="http://127.0.0.1",
                    memberId=1, preview={}, expiresAt="local")
        _, writer = await self.pair(ctx, dict(paired=True), dict(view=view, nonce="c"*32),
                                    dict(receipt=dict(operationId=str(uuid4()), state="done")))
        async def answer(*args):
            response = await self.tools["disconnect_confirmation_client"](ctx)
            self.assertEqual(response["result"]["reason"], "busy")
            return NS(action="accept", data=NS(approve=True, suffix=self.key[-6:]))
        ctx.elicit.side_effect = answer
        self.assert_original(await self.ask(ctx), "unverified_receipt")
        writer.close.assert_called_once()
        self.assert_original(await self.ask(ctx), "not_paired")

    async def test_expiry_while_deciding_drops_decision(self):
        ctx = self.host(NS(form={}))
        ctx.elicit.return_value = NS(action="accept", data=NS(trusted=True))
        view = dict(action="create", operationId=self.key, origin="http://127.0.0.1",
                    memberId=1, preview={}, expiresAt="local")
        with patch.object(forms, "time") as clock:
            clock.monotonic.return_value = 0
            _, writer = await self.pair(ctx, dict(paired=True), dict(view=view, nonce="d"*32))
            async def answer(*args):
                clock.monotonic.return_value = 901
                return NS(action="accept", data=NS(approve=True, suffix=self.key[-6:]))
            ctx.elicit.side_effect = answer
            self.assert_original(await self.ask(ctx), "pair_expired")
            self.assertEqual(len(writer.write.call_args_list), 2)
            writer.close.assert_called_once()

    async def test_transport_failure_cancels_challenge_only(self):
        for error in (TimeoutError(), McpError(ErrorData(code=-32601, message="host unavailable"))):
            ctx = self.host(NS(form={}))
            ctx.elicit.side_effect = [NS(action="accept", data=NS(trusted=True)), error]
            view = dict(action="create", operationId=self.key, origin="http://127.0.0.1",
                        memberId=1, preview={}, expiresAt="local")
            nonce = "e" * 32
            result, writer = await self.pair(ctx, dict(paired=True), dict(view=view, nonce=nonce),
                                             dict(cancelled=True))
            self.assertTrue(result["paired"])
            self.assert_original(await self.ask(self.host(NS(form={}))), "not_paired")
            reply = await self.ask(ctx)
            self.assert_original(reply, "form_timeout" if isinstance(error, TimeoutError) else "form_interrupted")
            if isinstance(error, TimeoutError):
                self.assertIn("超时", reply["notice"])
            self.assertEqual([c.args[0] for c in writer.write.call_args_list],
                             [b"paired\n", (self.key+"\n").encode(), (nonce+" cancel\n").encode()])
            writer.close.assert_called_once()
            self.assert_original(await self.ask(ctx), "not_paired")

    async def test_host_answer_after_deadline_never_sent_as_approval(self):
        ctx = self.host(NS(form={}))
        ctx.elicit.return_value = NS(action="accept", data=NS(trusted=True))
        view = dict(action="create", operationId=self.key, origin="http://127.0.0.1",
                    memberId=1, preview={}, expiresAt="local")
        nonce = "b"*32
        with patch.object(forms, "time") as clock:
            clock.monotonic.return_value = 0
            _, writer = await self.pair(ctx, dict(paired=True), dict(view=view, nonce=nonce, inline=True),
                                        dict(cancelled=True))
            async def late(text, form):
                clock.monotonic.return_value = 120
                selected = form.model_json_schema()["properties"]["decision"]["enum"][1]
                return NS(action="accept",data=form(decision=selected))
            ctx.elicit.side_effect = late
            self.assert_original(await self.ask(ctx),"form_timeout")
            self.assertEqual(writer.write.call_args.args[0],(nonce+" cancel\n").encode())
            writer.close.assert_called_once()
