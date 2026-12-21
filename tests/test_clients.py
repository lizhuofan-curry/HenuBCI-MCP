"""Offline regression checks for service views, client adapters and isolated updates."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import tomllib
import unittest
from unittest.mock import patch

import henubci
from henubci_mcp.runtime import updates
from henubci_mcp.runtime.catalog import COMMON, QUERIES, TASKS, selected
from henubci_mcp.runtime.clients import CLIENTS, render
from server import make_server


def cli(*args):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        code = henubci.main(list(args))
    assert code == 0
    return out.getvalue()


class Config(unittest.TestCase):
    def test_formats_and_paths(self):
        root = Path('/路径 with spaces/实验 "引号"')
        for client in CLIENTS:
            with self.subTest(client=client):
                raw = render(root, client=client, demo=True, profile="meeting,evidence")
                if client == "codex":
                    launch = tomllib.loads(raw)["mcp_servers"]["henubci_preview"]
                elif client == "vscode":
                    launch = json.loads(raw)["servers"]["henubci_preview"]
                    self.assertEqual(launch["type"], "stdio")
                elif client == "dsh":
                    row = json.loads(raw)[0]["insert"][0]
                    self.assertEqual(row["name"], "@deepseek-ai/dsh-mcp-client")
                    launch = row["config"]
                    self.assertEqual(launch["transport"], "stdio")
                    self.assertEqual(launch["serverName"], "henubci_preview")
                else:
                    launch = json.loads(raw)["mcpServers"]["henubci_preview"]
                self.assertEqual(launch["command"], str(root / ".venv/bin/python"))
                self.assertEqual(launch["args"], [str(root / "server.py"), "--demo",
                                                  "--profile", "meeting,evidence"])
                self.assertNotIn("env", launch)

    def test_no_mode_upgrade(self):
        with patch("henubci.call_local", side_effect=AssertionError("must not contact login service")):
            for client in CLIENTS:
                for args in (["--demo", "config", "--tasks", "--profile", "delivery"],
                             ["config", "--profile", "meeting,assign"],
                             ["config", "--tasks", "--profile", "meeting"]):
                    with self.assertRaises(updates.Problem):
                        cli(*args, "--client", client)
            with self.assertRaises(updates.Problem):
                cli("config", "--client", "codex", "--json")
            for profile in ("", "meeting,", "unknown", "home", "meeting,receipts"):
                with self.assertRaises(updates.Problem):
                    cli("doctor", "--profile", profile)

    def test_skill_examples(self):
        with patch("henubci.call_local", side_effect=AssertionError("no personal calls")):
            for cmd in ["doctor --profile meeting,evidence", "members 测试",
                        "meeting --members 2 --minutes 90 --basis net", "context 7",
                        "timeline 7", "weekly --tasks 7", "search 实验 --tasks 7"]:
                result = json.loads(cli("--demo", *cmd.split(), "--json"))
                self.assertEqual(result["source"], "模拟数据")
            files = json.loads(cli("--demo", "attachments", "7", "--json"))
            from examples.demo import FILE
            self.assertIn(FILE, json.dumps(files))
            text = json.loads(cli("--demo", "read", "7", FILE, "--start", "1", "--json"))
            self.assertEqual(text["source"], "模拟数据")


class Views(unittest.IsolatedAsyncioTestCase):
    async def test_every_static_group_and_diagnostics(self):
        for group, (_, members) in {**QUERIES, **TASKS}.items():
            tasks = group in TASKS
            flags = ["--profile", group] + (["--tasks"] if tasks else [])
            with self.subTest(group=group):
                expected = members | COMMON
                visible = {t.name for t in await make_server(tasks=tasks, profile=group).list_tools()}
                self.assertEqual(visible, expected)
                rows = json.loads(cli("catalog", *flags))
                self.assertEqual({t["tool"] for t in rows["tools"]}, expected)
                with patch("henubci.call_local", return_value={"data": {"connected": False}}):
                    self.assertEqual(json.loads(cli("doctor", *flags, "--json"))["registeredTools"], len(expected))

    async def test_groups_cover_all_tools_without_elevating_access(self):
        for tasks in (False, True):
            groups = [*QUERIES, *(TASKS if tasks else ())]
            full = {t.name for t in await make_server(tasks=tasks).list_tools()}
            with self.subTest(tasks=tasks):
                self.assertEqual(selected(",".join(groups), tasks), full)
                dynamic = json.loads(cli("catalog", "--dynamic", *(["--tasks"] if tasks else [])))
                self.assertEqual(set(dynamic["groups"]), {"home", *groups})
                self.assertEqual(set().union(*dynamic["groups"].values()),
                                 full | {"discover_tools", "load_tool_group"})

    async def test_union_and_hidden_tools(self):
        profile = "meeting,evidence,meeting"
        server = make_server(profile=profile, demo=True)
        self.assertEqual(len(await server.list_tools()), 18)
        self.assertEqual(selected(profile, False), selected("evidence,meeting", False))
        with self.assertRaisesRegex(Exception, "Unknown tool"):
            await server.call_tool("watch_task", {"task_id": 7, "confirm": True})
        combined = make_server(profile="evidence,delivery", tasks=True)
        names = {t.name for t in await combined.list_tools()}
        self.assertIn("request_task_confirmation", names)
        self.assertIn("get_task_timeline", names)
        self.assertNotIn("prepare_create_task", names)

    async def test_watch_does_not_advance_implicitly(self):
        for dynamic in (True, False):
            server = make_server(dynamic=dynamic, profile=None if dynamic else "watch")
            if dynamic:
                await server.call_tool("load_tool_group", {"group": "watch"})
            tool = next(t for t in await server.list_tools() if t.name == "get_task_changes")
            self.assertIs(tool.inputSchema["properties"]["advance"]["default"], False)
            with patch("server.call_local", return_value={"data": {}}) as bridge:
                await server.call_tool("get_task_changes", {"task_id": 7})
                self.assertFalse(bridge.call_args.args[1]["advance"])
                await server.call_tool("get_task_changes", {"task_id": 7, "advance": True})
                self.assertTrue(bridge.call_args.args[1]["advance"])


class SideBySide(unittest.TestCase):
    def test_source_consistency(self):
        root = Path(__file__).resolve().parents[1]
        from service import VERSION
        files = {name: (root / name).read_bytes() for name in updates.MODERN_FILES | updates.V11_FILES |
                 {"server.py", "connect.py", "service.py", "pyproject.toml", "uv.lock"}}
        updates.verify_sources(files, "v" + VERSION)
        for item in ["uv.lock", "service.py", "pyproject.toml", "henubci_mcp/runtime/clients.py"]:
            altered = files.copy()
            if item.endswith("clients.py"):
                del altered[item]
            else:
                altered[item] = altered[item].replace(VERSION.replace("-rc.", "rc").encode()
                    if item == "uv.lock" else VERSION.encode(), b"0.0.0")
            with self.assertRaises(updates.Problem):
                updates.verify_sources(altered, "v" + VERSION)

    def test_failed_install_preserves_existing_environment(self):
        with TemporaryDirectory() as d:
            old, new = Path(d) / "old", Path(d) / "new"
            old.mkdir()
            new.mkdir()
            marker = old / "sentinel"
            marker.write_text("original")
            with patch.dict(os.environ, UV_PROJECT_ENVIRONMENT=str(old), VIRTUAL_ENV=str(old)), \
                    patch("subprocess.run", side_effect=subprocess.TimeoutExpired("uv", 1)) as sync:
                with self.assertRaisesRegex(updates.Problem, "原目录未切换"):
                    updates.install_dependencies("uv", new)
                env = sync.call_args.kwargs["env"]
                self.assertNotIn("VIRTUAL_ENV", env)
                self.assertEqual(env["UV_PROJECT_ENVIRONMENT"], str(new.resolve() / ".venv"))
                self.assertEqual(os.environ["UV_PROJECT_ENVIRONMENT"], str(old))
            self.assertEqual(marker.read_text(), "original")
