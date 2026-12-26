"""Safety and UI contract tests. No interactive decisions or external processes."""
import asyncio
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from pydantic import ValidationError
from examples import antigravity_acp as acp
from henubci_mcp.tasks import interactive as ui


class Choices(unittest.TestCase):
    def setUp(self):
        self.view = {"action": "create", "operationId": str(uuid4())}
        self.form, self.read = ui.inline_form(self.view)
        self.options = self.form.model_json_schema()["properties"]["decision"]["enum"]

    def answer(self, text):
        return NS(action="accept", data=self.form(decision=text))

    def test_safe_default_and_explicit_actions(self):
        self.assertEqual(self.form.model_json_schema()["required"], ["decision"])
        self.assertEqual([self.read(self.answer(x))[0] for x in self.options],
                         ["cancel", "accept", "decline"])
        for action in ("cancel", "decline"):
            choice, issue = self.read(NS(action=action))
            self.assertEqual(choice, "cancel")
            self.assertEqual(issue[0], "form_cancelled")
            self.assertIn("没有返回任务决定", issue[1])
        self.assertIn("暂不处理", self.read(self.answer(self.options[0]))[1][1])
        with self.assertRaises(ValidationError):
            self.form(decision=self.options[1], approve=True)
        with self.assertRaises(ValidationError):
            self.form(decision=True)

    def test_old_selection_invalid_even_for_same_draft(self):
        _, new = ui.inline_form(self.view)
        for x in self.options[1:] + ["y", "确认", self.options[1] + " "]:
            self.assertEqual(new(self.answer(x))[0], "cancel")

    def test_limited_scope_and_full_preview(self):
        self.assertEqual(set(ui.INLINE_ACTIONS), {"create", "assign", "submit", "review"})
        for action in ui.INLINE_ACTIONS:
            form, _ = ui.inline_form(dict(self.view, action=action))
            labels = form.model_json_schema()["properties"]["decision"]["enum"]
            self.assertIn(ui.LABELS[action], labels[1])
            for label in labels[1:]:
                self.assertIn(self.view["operationId"][-6:], label)


class ACP(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.router = acp.Router()
        self.key = str(uuid4())
        self.send = patch.object(acp, "emit").start()
        self.addCleanup(patch.stopall)
        self.router.editor_message({"method": "session/new", "id": 1})
        self.router.agent_message({"id": 1, "result": {"sessionId": "s1"}})
        self.router.client = AsyncMock()

    def prompt(self, text, extra=None):
        return self.router.editor_message({"method":"session/prompt","id":3,"params":{
            "sessionId":"s1","prompt":[{"type":"text","text":text}, *(extra or [])]}})

    def test_explicit_caps_and_session_required(self):
        self.assertFalse(self.prompt("ordinary prompt"))
        self.assertTrue(self.prompt(acp.PAIR))
        self.router.forms = True
        self.assertTrue(self.prompt(acp.REVIEW + " " + self.key))
        self.assertTrue(self.prompt(acp.PAIR, [{"type":"image"}]))
        self.router.owner = "s2"
        self.assertTrue(self.prompt(acp.REVIEW + " " + self.key))
        self.assertIsNone(self.router.active)
        self.router.client.call_tool.assert_not_called()

    def test_commands_announced_only_when_supported(self):
        commands = [{"name": "existing", "description": "first"}]
        update = {"sessionUpdate": "available_commands_update", "availableCommands": commands}
        event = {"method": "session/update", "params": {"update": update}}
        self.router.agent_message(event)
        self.assertEqual(len(commands), 1)
        self.router.forms = True
        self.router.agent_message(event)
        self.router.agent_message(event)
        self.assertEqual([c["name"] for c in commands],
                         ["existing", "henubci-pair", "henubci-review", "henubci-status", "henubci-disconnect"])

    async def test_channel_lifecycle_bound_to_editor_session(self):
        router = self.router
        router.forms = True
        router.owner = "other"
        for cmd in (acp.STATUS, acp.LEAVE):
            self.assertTrue(self.prompt(cmd))
            router.client.call_tool.assert_not_called()
        router.owner = "s1"
        router.client.call_tool.side_effect = [
            NS(isError=False, structuredContent={"result":{"paired":True, "validSeconds":50}}),
            NS(isError=False, structuredContent={"result":{"disconnected":True}})]
        self.assertTrue(self.prompt(acp.STATUS))
        await router.active
        self.assertEqual(router.owner, "s1")
        self.assertTrue(self.prompt(acp.LEAVE))
        await router.active
        self.assertIsNone(router.owner)
        self.assertEqual([c.args for c in router.client.call_tool.await_args_list],
                         [("get_confirmation_status", {}), ("disconnect_confirmation_client", {})])

    async def test_form_only_consumes_its_own_response(self):
        router = self.router
        router.forms = True
        router.owner, router.key = "s1", self.key
        router.active = asyncio.current_task()
        form, _ = ui.inline_form({"operationId": self.key,"action":"create"})
        schema = form.model_json_schema()
        params = NS(requestedSchema=schema, message=f"布置任务\n编号 {self.key} · 本机模拟")
        task = asyncio.create_task(router.form(None, params))
        await asyncio.sleep(0)
        rid = self.send.call_args.args[0]["id"]
        self.assertTrue(router.editor_message({"id":rid + "-stale","result":{"action":"accept"}}))
        self.assertFalse(task.done())
        self.assertTrue(router.editor_message({"id":rid,"result":{"action":"accept",
            "content":{"decision":"确认"}}}))
        self.assertEqual((await task).action, "cancel")
        self.assertTrue(router.editor_message({"id":rid,"result":{"action":"accept"}}))
        self.assertFalse(router.editor_message({"id":4,"result":{}}))

    async def test_no_forward_of_mismatched_draft(self):
        self.router.owner = "s1"
        self.router.active = asyncio.current_task()
        self.router.key = self.key
        self.router.forms = True
        before = self.send.call_count
        form, _ = ui.inline_form({"operationId":self.key,"action":"review"})
        result = await self.router.form(None, NS(requestedSchema=form.model_json_schema(),
                                                 message="other draft"))
        self.assertEqual(result.action,"cancel")
        self.assertEqual(before, self.send.call_count)


class Sandbox(unittest.IsolatedAsyncioTestCase):
    async def test_two_tools_no_business_access(self):
        from examples.inline_demo import make_demo
        server = make_demo()
        tools = await server.list_tools()
        self.assertEqual({t.name for t in tools}, {"demo_inline_card", "demo_inline_result"})
        for t in tools:
            self.assertFalse(t.inputSchema["properties"])

    async def test_timeout_retains_draft_and_is_not_decline(self):
        from examples.inline_demo import make_demo
        for bad in (0, -1, True, 301):
            with self.assertRaises(ValueError):
                make_demo(wait_seconds=bad)
        server = make_demo(wait_seconds=300)
        ctx = NS(elicit=AsyncMock(side_effect=TimeoutError()))
        with patch("examples.inline_demo.forms",return_value=True):
            result = await server._tool_manager.call_tool("demo_inline_card", {}, context=ctx)
        self.assertEqual(result["reason"], "form_timeout")
        self.assertEqual(result["state"], "pending")
        self.assertIn("300 秒",ctx.elicit.call_args.args[0])
        self.assertEqual(ctx.elicit.await_count,1)
        data = await server._tool_manager.call_tool("demo_inline_result", {})
        self.assertEqual(data["lastReason"],"form_timeout")
        self.assertEqual([data[k] for k in ("pending","created","declined")],[1,0,0])

    async def test_demo_decisions_and_isolation(self):
        # Use actual stdio and a scripted form UI, never a personal bridge.
        from mcp import ClientSession, StdioServerParameters, types
        from mcp.client.stdio import stdio_client
        import sys
        from pathlib import Path
        options = iter([0, 1, 2])
        async def answer(ctx, params):
            self.assertIn("本机模拟", params.message)
            labels = params.requestedSchema["properties"]["decision"]["enum"]
            return types.ElicitResult(action="accept", content={"decision": labels[next(options)]})
        entry = Path(__file__).resolve().parents[1] / "examples" / "inline_demo.py"
        params = StdioServerParameters(command=sys.executable, args=["-B",str(entry)])
        async with stdio_client(params) as rw, ClientSession(*rw,elicitation_callback=answer) as host:
            await host.initialize()
            for state in ["pending", "done", "declined"]:
                result = await host.call_tool("demo_inline_card", {})
                self.assertEqual(result.structuredContent["state"],state)
            data = (await host.call_tool("demo_inline_result", {})).structuredContent
            self.assertEqual([data[k] for k in ("pending","created","declined")],[1,1,1])
        async with stdio_client(params) as rw, ClientSession(*rw) as host:
            await host.initialize()
            data = (await host.call_tool("demo_inline_card", {})).structuredContent
            self.assertEqual(data["reason"], "form_unavailable")
            self.assertEqual(data["created"] + data["declined"] + data["pending"],0)

class ReceiptChecks(unittest.IsolatedAsyncioTestCase):
    async def test_each_result_matches_original_even_after_timeout_and_late_response(self):
        from examples.inline_demo import make_demo
        server = make_demo()
        ctx = NS()
        call = server._tool_manager.call_tool
        choices = iter([2,0,1])
        with patch("examples.inline_demo.forms",return_value=True),patch("examples.inline_demo.time") as clock:
            clock.monotonic.return_value=0
            async def answer(text, form):
                n=next(choices)
                if n==1:
                    clock.monotonic.return_value=110
                return NS(action="accept",data=form(decision=form.model_json_schema()['properties']['decision']['enum'][n]))
            ctx.elicit=answer
            cards=[await call('demo_inline_card',{},context=ctx) for _ in range(3)]
            read=await call('demo_inline_result',{})
        self.assertEqual([r['state'] for r in cards],['declined','pending','pending'])
        self.assertEqual([r['reason'] for r in cards],[None,'form_cancelled','form_timeout'])
        self.assertEqual(len(set(r['operationId'] for r in cards)),3)
        self.assertEqual(read['receipts'],[{k:r[k] for k in ['operationId','state','reason']} for r in reversed(cards)])
        self.assertEqual((read['created'],read['declined'],read['pending']),(0,1,2))

    async def test_negative_mode_cannot_create_even_if_client_invents_choice(self):
        from examples.inline_demo import make_demo
        call=make_demo(negative_only=True)._tool_manager.call_tool
        seen=[]
        async def answer(text, form):
            options=form.model_json_schema()['properties']['decision']['enum']
            self.assertEqual(len(options),2)
            self.assertTrue(options[1].startswith("拒绝此草稿"))
            seen.append(text)
            value=options[1].replace("拒绝此草稿","确认布置任务") if len(seen)==1 else options[0]
            return NS(action='accept',data=form(decision=value))
        with patch("examples.inline_demo.forms",return_value=True):
            out=[await call("demo_inline_card",{},context=NS(elicit=answer)) for _ in range(4)]
        self.assertEqual([r["created"] for r in out],[0]*4)
        self.assertEqual(out[0]["reason"],"invalid_form")
        self.assertIn("15 秒",seen[2])
        self.assertEqual(out[-1]["reason"],"series_finished")
