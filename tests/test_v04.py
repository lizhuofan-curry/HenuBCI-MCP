"""Only synthetic documents, isolated directories and MockTransport."""

import hashlib
import io
import os
import socket
import stat
import tempfile
import unittest
from contextlib import contextmanager, chdir
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
import zipfile
import httpx

from connect import check_socket, exclusive_login, bridge, session
from control_center import Center, usage
from examples.demo import FILE, SECOND, fixture, respond
from service import Queries, Problem, dispatch
from server import call_local
from henubci_mcp.runtime.tool_metrics import record
from henubci_mcp.runtime.updates import latest, stage, version
from henubci_mcp.tasks.workflows import ZONE


class Workflows(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.q = self.make()

    def make(self, handler=respond, member=1, origin="https://fixture.invalid"):
        c = self.enterContext(httpx.Client(base_url=origin, transport=httpx.MockTransport(handler)))
        return Queries(c, member, root=self.root)

    def test_round_boundaries(self):
        self.assertEqual(self.q.get_task_progress(7)["submissions"], [])
        p = self.q.get_task_progress(7, round_id=6)
        self.assertEqual(p["versionsByStatus"], {"approved": 1, "returned": 3})
        self.assertEqual(len(p["formerExecutors"]), 1)
        self.assertNotIn("completionRate", p)
        events = self.q.get_task_timeline(7)["events"]
        self.assertEqual([e["event"] for e in events].count("reviewed"), 4)
        self.assertEqual([e["at"] for e in events], sorted(e["at"] for e in events))
        self.assertEqual(events[0]["event"], "published")
        self.assertEqual(events[-1]["event"], "reopened")
        self.assertNotIn("PRIVATE", str(events))

    def test_due_edges(self):
        start = datetime(2026, 1, 2, 23, 58, tzinfo=ZONE)
        items = [
            dict(id=i, deadline=(start + timedelta(hours=h)).isoformat())
            for i, h in enumerate((-1, 0, 1, 24, 25, 168, 169))
        ]
        items.append(dict(id=7, deadline=None))
        with (
            patch("henubci_mcp.tasks.workflows.now", return_value=start),
            patch.object(self.q, "list_tasks", return_value=dict(total=28, nextOffset=20, tasks=items)),
        ):
            d = self.q.get_deadline_overview()
            self.assertEqual(
                [len(d[k]) for k in ("overdue", "within24h", "upcoming", "noDeadline")], [2, 2, 2, 1]
            )
            self.assertEqual((d["nextOffset"], d["outsideWindow"]), (20, 1))
        for days in (0, 32):
            self.assertIn("error", dispatch(self.q, "get_deadline_overview", dict(days=days)))

    def test_read_only_brief(self):
        requests = []

        def capture(req):
            requests.append((req.method, req.url.path))
            return respond(req)

        q = self.make(capture)
        brief = q.get_daily_briefing()
        self.assertEqual(brief["courses"][0]["title"], "示例课程")
        self.assertEqual(brief["unreadByTask"]["messages"][0]["unread"], 1)
        self.assertEqual(q.get_task_notifications(7, category="review")["messages"], [])
        self.assertEqual(q.get_task_notifications(7), q.get_task_notifications(7))
        self.assertEqual(
            set(requests), {("GET", "/api/my/workbench"), ("POST", "/api/notifications/search")}
        )
        self.assertNotIn("PRIVATE", str(brief))

    def test_snapshots_and_review(self):
        changed = False

        def handler(req):
            if not changed:
                return respond(req)
            raw = respond(req).json()
            data = raw["data"]
            data["round"]["description"] = "新要求"
            data["members"][0]["name"] = "新成员"
            if data["submissions"]:
                data["submissions"][0]["feedback"] = "新验收意见"
            return httpx.Response(200, json=raw)

        q = self.make(handler)
        self.assertTrue(q.get_task_changes(7)["firstCheck"])
        snap = next(self.root.rglob("7.json"))
        original = snap.read_text()
        self.assertEqual(stat.S_IMODE(snap.stat().st_mode), 0o600)
        for secret in ("已核验", "模拟", "测试同学", "任务", "实验记录", FILE, "https://"):
            self.assertNotIn(secret, original)
        changed = True
        out = q.get_task_changes(7, False)
        self.assertIn("description", out["changedFields"])
        self.assertIn("roster", out["changedFields"])
        self.assertTrue(out["reviewChanges"])
        self.assertEqual(snap.read_text(), original)
        self.assertFalse(q.get_task_changes(7)["firstCheck"])
        self.assertFalse(q.get_task_changes(7)["reviewChanges"])
        self.assertFalse(self.make(handler).get_task_changes(7)["firstCheck"])
        self.assertTrue(self.make(member=2).get_task_changes(7)["firstCheck"])
        self.assertTrue(self.make(origin="https://second.invalid").get_task_changes(7)["firstCheck"])

    def test_partial_keeps_baseline(self):
        self.q.get_task_changes(7)
        snap = next(self.root.rglob("7.json"))
        baseline = snap.read_bytes()
        with patch.object(self.q, "get_task_full_context", return_value={"historyComplete": False}):
            with self.assertRaises(Problem):
                self.q.get_task_changes(7)
        self.assertEqual(snap.read_bytes(), baseline)
        with self.assertRaises(Problem):
            self.make(lambda r: httpx.Response(403)).get_task_changes(7)
        self.assertEqual(snap.read_bytes(), baseline)

    def test_brief_does_not_advance_changes(self):
        self.q.get_task_changes(7)
        path = next(self.root.rglob("7.json"))
        data = path.read_bytes()
        brief = self.q.get_daily_briefing([7, 9])
        self.assertEqual([c["firstCheck"] for c in brief["changes"]], [False, True])
        self.assertFalse(any(c["saved"] for c in brief["changes"]))
        self.assertEqual(data, path.read_bytes())
        self.assertFalse((path.parent / "9.json").exists())

    def test_new_submission(self):
        self.q.get_task_changes(7)

        def handler(req):
            raw = respond(req).json()
            data = raw["data"]
            if not req.url.params.get("before"):
                data["submissions"].insert(
                    0, dict(data["submissions"][0], id=5, version=5, status="pending")
                )
            return httpx.Response(200, json=raw)

        out = self.make(handler).get_task_changes(7)
        self.assertEqual(
            out["newSubmissions"],
            [
                dict(
                    id=5,
                    roundNumber=1,
                    version=5,
                    status="pending",
                    reviewedAt="2026-01-02T09:00:00+08:00",
                )
            ],
        )

    def test_index_and_references(self):
        denied = False

        def handler(req):
            return httpx.Response(403) if denied else respond(req)

        q = self.make(handler)
        out = q.search_all_attachments("实验表", [7, 9])
        self.assertEqual([m["taskId"] for m in out["matches"]], [7, 9])
        self.assertEqual([r["roundNumber"] for r in out["matches"][0]["references"]], [2, 1])
        self.assertEqual(out["issues"][0]["reason"], "no_text")
        self.assertFalse(out["complete"])
        self.assertEqual(q.search_all_attachments("实验", [7, 9])["indexHits"], 2)
        self.assertFalse(q.search_all_attachments("!:", [9])["matches"])
        self.assertTrue(q.search_all_attachments("!:", [9])["complete"])
        self.assertEqual(q.get_cache_status()["indexSections"], 2)
        self.assertEqual(self.make(member=2).get_cache_status()["indexSections"], 0)
        denied = True
        with self.assertRaises(Problem):
            q.search_all_attachments("实验", [7])
        self.assertEqual(q.get_cache_status()["indexSections"], 0)

    def test_clear_and_expire(self):
        self.q.search_all_attachments("实验", [9])
        self.assertEqual(self.q.clear_preview_cache(True)["clearedIndexSections"], 1)
        self.assertEqual(self.q.get_cache_status()["indexSections"], 0)
        self.q.search_all_attachments("实验", [9])
        with patch("henubci_mcp.attachments.attachment_index.time.monotonic", return_value=10**12):
            self.assertEqual(self.q.get_cache_status()["indexSections"], 0)

    def text_query(self, content):
        def handler(req):
            if req.url.path.endswith("/snapshot"):
                raw = respond(req).json()
                raw["data"]["round"]["attachments"][0]["size"] = len(content)
                return httpx.Response(200, json=raw)
            return httpx.Response(
                200, content=content, headers={"Content-Type": "application/octet-stream"}
            )

        return self.make(handler)

    def test_long_section_cursor_and_literal(self):
        for filler in (0, 12001):
            q = self.text_query(("甲" * filler + "a.b " * 65).encode())
            opts = {}
            offsets = []
            for i in range(4):
                result = q.search_all_attachments("A.B", [9], **opts)
                offsets.extend(m["offset"] for m in result["matches"])
                if not result["next"]:
                    break
                self.assertFalse(result["complete"])
                opts = result["next"]
            self.assertEqual(offsets, list(range(filler, filler + 260, 4)))
            with self.assertRaises(Problem):
                q.search_all_attachments("aac", [9], **opts)

    def test_all_scope_and_validation(self):
        for args in [
            dict(),
            dict(all_tasks=True, task_ids=[7]),
            dict(all_tasks=1),
            dict(task_ids=[9], cursor="bad"),
            dict(task_ids=[7] * 11),
            dict(task_ids=[-7]),
        ]:
            self.assertIn(
                "error", dispatch(self.q, "search_all_attachments", dict(keyword="测试", **args))
            )
        self.assertEqual(
            [m["taskId"] for m in self.q.search_all_attachments("实验", all_tasks=True)["matches"]],
            [9, 7],
        )

    def test_manifest_and_task_paging(self):
        q = self.text_query(("测" * 40).encode())
        result = q.search_all_attachments("测", [9])
        changed = self.text_query(("测" * 41).encode())
        with self.assertRaises(Problem):
            changed.search_all_attachments("测", [9], **result["next"])

        def tasks(before=None):
            return {
                "tasks": [{"id": i} for i in (9, 8, 7, 6, 5) if not before or i < before],
                "nextBefore": None,
            }

        with (
            patch.object(self.q, "search_tasks", side_effect=tasks),
            patch.object(
                self.q,
                "list_task_attachments",
                return_value=dict(rounds=[], attachments=[], nextBefore=None),
            ),
        ):
            initial = self.q.search_all_attachments("测", all_tasks=True)
            last = self.q.search_all_attachments("测", all_tasks=True, **initial["next"])
            self.assertIsNone(last["next"])
            self.assertEqual(initial["taskIds"] + last["taskIds"], [9, 8, 7, 6, 5])

    def test_fts_fallback(self):
        for fts in (True, False):
            q = self.text_query("Unity 示例：实验表，个数 123。".encode())
            if not fts:
                q.files.search_index().fts = False
            for term in ("UNITY", "实验表", "1", "123", "示例", "，"):
                self.assertEqual(len(q.search_all_attachments(term, [9])["matches"]), 1)
            self.assertFalse(q.search_all_attachments("unitz", [9])["matches"])

    def test_compare_two_tasks(self):
        left = dict(task_id=7, file_id=FILE)
        right = dict(task_id=9, file_id=SECOND)
        out = dispatch(self.q, "compare_attachments", dict(left=left, right=right))["data"]
        self.assertFalse(out["sameText"])
        self.assertIn("复核", out["diff"])
        self.assertTrue(out["complete"])
        for bad in (
            dict(left, task_id=9),
            dict(left, path="/tmp/no"),
            dict(left, url="https://fixture.invalid"),
        ):
            self.assertIn("error", dispatch(self.q, "compare_attachments", dict(left=bad, right=right)))

    def test_shared_stats_path(self):
        parent = self.root / "Library/Application Support/HenuBCI-Stats"
        parent.mkdir(mode=0o700, parents=True)
        shared = parent / "tool-usage.sqlite3"
        link = self.root / "stats.sqlite"
        link.symlink_to(shared)
        with patch("henubci_mcp.runtime.tool_metrics.DB", link), patch("control_center.DB", link), patch.object(
            Path, "home", return_value=self.root
        ), patch.dict(os.environ, HENUBCI_MCP_STATS="1"):
            record("list_tasks", True, 9)
            self.assertEqual(usage(link), [("list_tasks", 1, 100.0, 9.0)])
            other = self.root / "other.sqlite"
            other.symlink_to(shared)
            self.assertEqual(usage(other), [])
            parent.chmod(0o755)
            self.assertEqual(usage(link), [])

    def test_stats_local(self):
        path = self.root / "stats.sqlite"
        with patch("henubci_mcp.runtime.tool_metrics.DB", path), patch.dict(os.environ, HENUBCI_MCP_STATS="1"):
            record("list_tasks", True, 8)
            record("list_tasks", False, 2)
            self.assertEqual(usage(path), [("list_tasks", 2, 50.0, 5.0)])


class LoginFlow(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(chdir(self.root))

    def test_collision_and_recovery(self):
        with exclusive_login():
            with self.assertRaises(Problem):
                with exclusive_login():
                    self.fail()
        sock = self.enterContext(socket.socket(socket.AF_UNIX))
        sock.bind(".personal.sock")
        sock.listen()
        self.assertEqual(check_socket(), "active")
        with self.assertRaises(Problem):
            with exclusive_login():
                self.fail()
        sock.close()
        with exclusive_login():
            self.assertEqual(check_socket(), "free")
        self.assertEqual(len(list(self.root.glob(".personal.sock.stale-*"))), 1)

    def test_preserve_unrelated_files(self):
        path = Path(".personal.sock")
        path.write_text("other")
        with self.assertRaises(Problem):
            check_socket()
        self.assertEqual(path.read_text(), "other")
        path.unlink()
        path.symlink_to("absent")
        with self.assertRaises(Problem):
            check_socket()
        self.assertTrue(path.is_symlink())

    def test_switch_and_cleanup(self):
        q = fixture()
        self.addCleanup(q.client.close)
        with bridge(q):
            self.assertTrue(call_local("get_connection_status", {})["data"]["connected"])
            self.assertEqual(check_socket(), "active")
            self.assertIn("error", call_local("restart_login", {}))
        self.assertFalse(Path(".personal.sock").exists())

    def test_center_switch(self):
        closed = []

        @contextmanager
        def fake_session():
            q = fixture()
            try:
                with bridge(q) as service:
                    yield service
            finally:
                closed.append(1)
                q.client.close()

        with (
            patch("control_center.session", fake_session),
            patch("builtins.input", side_effect=["YES", "YES"]),
        ):
            c = Center()
            c.manage("1")
            self.assertTrue(c.call("get_connection_status")["connected"])
            c.manage("3")
            self.assertEqual(len(closed), 1)
            c.manage("7")
            self.assertIsNone(c.owned)
            self.assertEqual(len(closed), 2)
            c.close()

    def test_cancelled_login(self):
        with (
            patch.dict(os.environ, HENUBCI_ORIGIN="https://fixture.invalid"),
            patch("builtins.input", return_value="NO"),
        ):
            with self.assertRaises(Problem):
                with session():
                    self.fail()
        self.assertFalse(Path(".personal.sock").exists())


class UpdateFlow(unittest.TestCase):
    def test_release_candidate_does_not_join_stable_channel(self):
        rc = "v0.9.0-rc.1"
        self.assertLess(version("v0.7.1"), version(rc))
        self.assertLess(version("0.9.0.dev1"), version(rc))
        self.assertLess(version(rc), version("0.9.0-rc.2"))
        self.assertLess(version(rc), version("v0.9.0"))
        with self.assertRaises(Problem):
            version("0.9.0-rc.")
        for candidate in (rc, "v0.14.0.dev1", "v0.14.0.dev2", "v0.14.0.dev3", "v0.14.0-rc.1", "v0.14.0rc1", "v0.14.0-rc.2", "v0.14.0rc2"):
            with self.subTest(candidate=candidate), httpx.Client(transport=httpx.MockTransport(
                lambda req: httpx.Response(200, json=dict(tag_name=candidate, draft=False, prerelease=False))
            )) as client:
                with self.assertRaises(Problem):
                    latest(client)
                with self.assertRaises(Problem):
                    stage(client, candidate, Path("."))


    def test_upgrade_and_checksum(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.assertLess(version("0.4.0.dev0"), version("v0.4.0"))
        self.assertLess(version("v0.3.0"), version("0.4.0.dev0"))
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, "w") as z:
            for name in ("server.py", "connect.py", "service.py", "uv.lock", "pyproject.toml"):
                z.writestr("HenuBCI-MCP-v0.4.0/" + name, '[project]\nversion="0.4.0"')
        zip_bytes = payload.getvalue()
        check = hashlib.sha256(zip_bytes).hexdigest()

        def handler(req):
            if req.url.path.endswith("latest"):
                return httpx.Response(200, json=dict(tag_name="v0.4.0", draft=False, prerelease=False))
            if req.url.path.endswith(".sha256"):
                return httpx.Response(200, text=check + "  HenuBCI-MCP-v0.4.0.zip")
            return httpx.Response(200, content=zip_bytes)

        client = self.enterContext(httpx.Client(transport=httpx.MockTransport(handler)))
        self.assertEqual(latest(client), "v0.4.0")
        folder = stage(client, "v0.4.0", root)
        self.assertEqual(folder.parent, root)
        self.assertTrue((folder / "server.py").exists())
        check = "bad"
        with self.assertRaises(Problem):
            stage(client, "v0.4.0", root)
        self.assertEqual(len(list(root.iterdir())), 1)
