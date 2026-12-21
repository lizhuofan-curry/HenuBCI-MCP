"""Offline contracts for grouped MCP, terminal adapters, time and upgrade paths."""
from contextlib import redirect_stdout, redirect_stderr
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib
import unittest
from unittest.mock import patch
import zipfile

from examples import demo
from henubci import main, parse
from henubci_mcp.runtime import updates
from henubci_mcp.runtime.catalog import COMMANDS, EXTRA, PROFILES, LOCAL_EFFECTS
from henubci_mcp.tasks.interactive import INTERACTIVE
from henubci_mcp.tasks.operations import TASK_TOOLS
from server import make_server
from service import today, TOOLS


def cli(*args):
    out = io.StringIO()
    with redirect_stdout(out):
        code = main(list(args))
    return code, out.getvalue()


class Discovery(unittest.IsolatedAsyncioTestCase):
    async def test_exact_scopes_and_diagnostics(self):
        for profile, count in dict(daily=12, meeting=9, evidence=11, delivery=18).items():
            tasks = profile == "delivery"
            mcp = make_server(tasks=tasks, profile=profile, demo=not tasks)
            tools = await mcp.list_tools()
            self.assertEqual(len(tools), count)
            self.assertEqual({t.name for t in tools}, PROFILES[profile])
            if not tasks:
                self.assertTrue(all(t.annotations.readOnlyHint for t in tools))
                self.assertFalse(set(PROFILES[profile]) & set(TASK_TOOLS))
            with patch("server.call_local",return_value={"data":{"state":"disconnected","connected":False}}):
                _, data = await mcp.call_tool("diagnose_connection", {"client_tool_count":count})
                self.assertEqual(data["result"]["registeredTools"], count)
                self.assertEqual(data["result"]["profile"], profile)
                with self.assertRaises(Exception) as err:
                    await mcp.call_tool("prepare_create_task", {})
                self.assertIn("Unknown tool", str(err.exception))

    async def test_no_implicit_task_grant(self):
        for options in (dict(profile="delivery"), dict(profile="daily",tasks=True),
                        dict(profile="delivery",demo=True,tasks=True),dict(profile="other")):
            with self.assertRaises(ValueError):
                make_server(**options)
        group = make_server(tasks=True,profile="delivery")
        with patch("server.call_local", return_value={"error":"没有任务权限"}) as call:
            with self.assertRaisesRegex(Exception, "没有任务权限"):
                await group.call_tool("prepare_submit_result", {"task_id":7, "body":"说明"})
            self.assertEqual(call.call_count, 1)

    async def test_meeting_defaults_and_legacy(self):
        for profile, expected in [(None, "elapsed"), ("daily","net"),("meeting","net")]:
            mcp = make_server(demo=True, profile=profile)
            desc = next(t for t in await mcp.list_tools() if t.name=="find_meeting_slots")
            self.assertEqual(desc.inputSchema["properties"]["basis"]["default"],expected)
            _, out = await mcp.call_tool("find_meeting_slots", {"member_ids":[2],"minutes":95})
            self.assertEqual(out["result"]["timeBasis"],expected)
            self.assertEqual(bool(out["result"]["slots"]),expected=="elapsed")
            self.assertIn("模拟", out["source"])


class Commands(unittest.TestCase):
    def test_all_adapters(self):
        self.assertEqual(len(EXTRA),36)
        self.assertEqual(set(TOOLS) | set(TASK_TOOLS), set(COMMANDS.values()) & (set(TOOLS)|set(TASK_TOOLS)))
        code, raw = cli("catalog","--tasks","--json")
        self.assertEqual(code,0)
        self.assertEqual({r["tool"] for r in json.loads(raw)["tools"]},set(TOOLS)|set(TASK_TOOLS)|set(INTERACTIVE))

    def test_all_new_commands_dispatch(self):
        entry = '{"task_id":7,"file_id":"22222222-2222-4222-8222-222222222222"}'
        f = '7 22222222-2222-4222-8222-222222222222'
        samples = {
            "knowledge":"实验 --tasks 7",
            "free":"2026-01-01 --members 2", "attachments":"7", "open-file":f,
            "download":f+" --confirm-save", "attachment":f, "meeting":"--members 2",
            "plan":"--tasks 7", "work-detail":"2", "work-history":"2026-01-01 2026-01-02",
            "clear-cache":"--confirm", "context":"7", "versions":"7 3 4", "read":f,
            "find-text":f+" 关键词", "watch":"7 --confirm", "unwatch":"7 --confirm",
            "watch-history":"7", "progress":"7", "timeline":"7", "changes":"7",
            "compare-files":"--left "+entry+" --right "+entry,
        }
        for name, tool in EXTRA.items():
            with self.subTest(name=name), patch("henubci.call_local",return_value={"data":{}}) as call:
                self.assertEqual(cli(name,*samples.get(name,"").split(),"--json")[0],0)
                self.assertEqual(call.call_args.args[0],tool)
                kwargs = call.call_args.args[1]
                from inspect import signature
                signature(TOOLS[tool]).bind(None,**kwargs)
                if name == "changes":
                    self.assertIs(kwargs["advance"],False)

    def test_no_demo_and_live_mix(self):
        for cmd in ("login", "decide", "create", "watch", "clear-cache","open-file","download"):
            with self.subTest(cmd=cmd), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parse(["--demo",cmd])
        with patch("henubci.call_local",side_effect=AssertionError("live call")):
            for argv in ("context 7","timeline 7","weekly --tasks 7","meeting --members 2","members 测试","doctor"):
                code, result = cli("--demo", *argv.split(),"--json")
                self.assertEqual(code,0)
                self.assertEqual(json.loads(result)["source"],"模拟数据")
        for argv in ("watch 7","unwatch 7","clear-cache","download 7 x --confirm"):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parse(argv.split())

    def test_config(self):
        parsed = tomllib.loads(cli("--demo","config","--profile","meeting","--format","toml")[1])
        entry = parsed["mcp_servers"]["henubci_preview"]
        self.assertTrue(Path(entry["args"][0]).is_absolute())
        self.assertEqual(entry["args"][1:],["--demo","--profile","meeting"])
        with self.assertRaises(updates.Problem):
            cli("config","--profile","delivery")
        self.assertEqual(json.loads(cli("config","--profile","delivery","--tasks")[1])
                         ["mcpServers"]["henubci_preview"]["args"][1:],["--tasks","--profile","delivery"])

    def test_readonly_default_preserves_local_state(self):
        self.assertTrue(LOCAL_EFFECTS.isdisjoint(PROFILES["evidence"]))
        with patch("henubci.call_local",return_value={"data":{}}) as call:
            cli("check","--json")
            self.assertFalse(call.call_args.args[1]["advance"])
        with patch("henubci.call_local",return_value={"data":{"connected":True,"taskProposals":True}}) as call:
            cli("doctor","--profile","daily")
            call.assert_called_once_with("get_connection_status",{})


class TimeRules(unittest.TestCase):
    def test_net_and_span(self):
        q=demo.fixture()
        d=today()
        self.assertEqual(q.find_common_free_time(d,[2],95,"net")["ranges"],[])
        row=q.find_common_free_time(d,[2],90,"net")["ranges"][0]
        self.assertEqual((row["netMinutes"],row["elapsedMinutes"]),(90,100))
        out=q.find_meeting_slots([2], minutes=90, basis="net")
        self.assertTrue(all(x["end"]=="15:40" for x in out["slots"]))
        self.assertFalse(q.find_meeting_slots([2], minutes=95, basis="net")["slots"])
        old=q.find_meeting_slots([2], minutes=95)["slots"][0]
        self.assertEqual((old["netMinutes"],old["elapsedMinutes"]),(85,95))
        self.assertFalse(q.find_meeting_slots([2],minutes=60,earliest="14:10",basis="net")["slots"])

    def test_gap_boundary_and_missing_period(self):
        from henubci_mcp.schedule.planning import free_ranges
        day=dict(ranges=[dict(startPeriod=1,endPeriod=2)])
        data=dict(periods=[dict(periodNo=1,startTime="08:00",endTime="08:45"),
                           dict(periodNo=2,startTime="09:05",endTime="09:50")])
        self.assertEqual(len(free_ranges(data,day,90)),1)
        data["periods"][1]["startTime"]="09:06"
        self.assertEqual(free_ranges(data,day,60),[])
        data["periods"].pop()
        with self.assertRaises(updates.Problem):
            free_ranges(data,day,30)


class Upgrade(unittest.TestCase):
    def test_stage_extended_and_reject_other_files(self):
        for filename, good in [("LICENSE",True), ("skills/henubci/SKILL.md",True),
                               ("skills/henubci/agents/openai.yaml",True),
                               ("skills/henubci/scripts/custom.py",False),("../wrong.py",False),
                               ("Server.py",False),("private/cache.json",False)]:
            archive=io.BytesIO()
            with zipfile.ZipFile(archive,"w") as z:
                files = dict.fromkeys(updates.MODERN_FILES | updates.V11_FILES | {"server.py", "connect.py", filename}, "")
                files.update({
                    "pyproject.toml": '[project]\nname="henubci-mcp"\nversion="1.0.0"',
                    "service.py": 'VERSION = "1.0.0"',
                    "uv.lock": '[[package]]\nname="henubci-mcp"\nversion="1.0.0"',
                })
                for item, body in files.items():
                    z.writestr("HenuBCI-MCP-v1.0.0/"+item, body)
            data=archive.getvalue()
            digest=(hashlib.sha256(data).hexdigest()+"  HenuBCI-MCP-v1.0.0.zip").encode()
            with TemporaryDirectory() as root, patch.object(updates,"fetch",side_effect=[digest,data]):
                if good:
                    path=updates.stage(None,"v1.0.0",Path(root))
                    self.assertTrue((path/filename).is_file())
                else:
                    with self.assertRaises(updates.Problem):
                        updates.stage(None,"v1.0.0",Path(root))
                    self.assertEqual(list(Path(root).iterdir()),[])


class Minutes(unittest.TestCase):
    def test_export_omits_private_text_and_marks_partial(self):
        from examples.minutes import render
        code, raw = cli("--demo", "timeline", "7", "--json")
        self.assertEqual(code, 0)
        data = json.loads(raw)
        data["events"][0]["title"] = "PRIVATE"
        result = render(data)
        self.assertIn("模拟数据", result)
        self.assertIn("验收 · 退回", result)
        self.assertIn("验收 · 通过", result)
        self.assertNotIn("PRIVATE", result)
        self.assertNotIn("模拟老师", result)
        data["nextBefore"] = 4
        self.assertIn("仅覆盖本批", render(data))
        data["taskId"] = True
        with self.assertRaises(ValueError):
            render(data)
