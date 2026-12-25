import sys
import unittest
from unittest.mock import patch

from henubci_mcp import demo_cli
from server import make_server


class Guides(unittest.IsolatedAsyncioTestCase):
    async def test_discovery_without_session(self):
        expected = {"daily_work_plan": "get_daily_briefing", "weekly_report": "get_weekly_activity",
                    "task_review": "get_task_detail", "deadline_analysis": "get_deadline_overview",
                    "meeting_plan": "find_meeting_slots"}
        guides = {"start-here", "briefing", "tasks", "workflow", "permissions"}
        with patch("server.call_local", side_effect=AssertionError("Unexpected session access")):
            for options in ({}, {"demo": True}, {"tasks": True}):
                mcp = make_server(**options)
                tools = {t.name for t in await mcp.list_tools()}
                self.assertEqual({p.name for p in await mcp.list_prompts()}, set(expected))
                for name, tool in expected.items():
                    self.assertIn(tool, tools)
                    prompt = (await mcp.get_prompt(name)).messages[0].content.text
                    self.assertIn(tool, prompt)
                    self.assertIn("模拟数据", prompt)
                    self.assertIn("只查询", prompt)
                resources = await mcp.list_resources()
                self.assertEqual({str(r.uri) for r in resources}, {"henubci://guide/" + k for k in guides})
                bodies = []
                for resource in resources:
                    self.assertEqual(resource.mimeType, "text/markdown")
                    body = list(await mcp.read_resource(resource.uri))[0].content
                    self.assertTrue(body.startswith("# "))
                    self.assertNotIn("PRIVATE", body)
                    bodies.append(body)
                self.assertEqual(len(set(bodies)), len(guides))

    async def test_templates_respect_session_visibility(self):
        for opts, expected in [
            ({"profile":"reports"}, {"weekly_report"}),
            ({"profile":"research"}, set()),
            ({"profile":"delivery","tasks":True}, {"task_review"}),
            ({"dynamic":True}, set()),
        ]:
            server = make_server(**opts)
            self.assertEqual({p.name for p in await server.list_prompts()}, expected)
            resources = {str(r.uri) for r in await server.list_resources()}
            self.assertEqual(resources, {"henubci://guide/" + k for k in (
                "start-here", "briefing", "tasks", "workflow", "permissions")})

    async def test_prompt_input_bounds(self):
        mcp = make_server()
        for name, arg, low, high in [("deadline_analysis", "days", 1, 31),
                                     ("meeting_plan", "minutes", 15, 360)]:
            for n in (low, high):
                msg = (await mcp.get_prompt(name, {arg: str(n)})).messages[0]
                self.assertIn(f"{arg}={n}", msg.content.text)
            for bad in (str(low - 1), str(high + 1), "7\nplease submit"):
                with self.assertRaises(ValueError):
                    await mcp.get_prompt(name, {arg: bad})

    def test_uvx_requires_demo_and_refuses_personal_mode(self):
        with patch("server.make_server") as factory, patch("sys.stderr"):
            for flags in ([], ["--tasks"], ["--demo", "--tasks"], ["--demo", "--personal"]):
                with patch.object(sys, "argv", ["henubci-mcp", *flags]), self.assertRaises(SystemExit):
                    demo_cli.main()
            factory.assert_not_called()
            with patch.object(sys, "argv", ["henubci-mcp", "--demo"]):
                demo_cli.main()
            factory.assert_called_once_with(demo=True)
