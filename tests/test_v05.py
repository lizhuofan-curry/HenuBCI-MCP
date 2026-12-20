"""No production endpoint, desktop packages or existing account required."""

import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch
import httpx
from examples import demo
from henubci_mcp.ui.desktop_session import DesktopSession
from service import Queries, dispatch, Problem
from henubci_mcp.tasks import watchlist


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.client = self.enterContext(
            httpx.Client(base_url="https://fixture.invalid", transport=httpx.MockTransport(demo.respond))
        )
        self.q = Queries(self.client, 1, root=self.root)
        self.q.watch_task(7, True)

    def test_snapshot_and_history(self):
        path = watchlist.folder(self.q) / "7.json"
        start = path.read_bytes()
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        original = self.q.get_task_full_context

        def changed(*a, **k):
            d = original(*a, **k)
            d["round"]["description"] = "new secret"
            d["submissions"][0]["feedback"] = "review secret"
            return d

        with patch.object(self.q, "get_task_full_context", changed):
            self.assertFalse(self.q.watch_task(7, True)["added"])
            found = self.q.get_personal_briefing()["watch"]["items"][0]
            self.assertEqual(set(found["fields"]), {"description", "review"})
            self.assertEqual(path.read_bytes(), start)
            self.q.check_watched_tasks(advance=True)
            self.q.check_watched_tasks(advance=True)
        self.assertEqual(len(Queries(self.client, 1, root=self.root).get_watch_history(7)["events"]), 1)
        for secret in ["secret", "测试同学", "模拟", "PRIVATE", demo.FILE, "https://"]:
            self.assertNotIn(secret, path.read_text())

    def test_independent_account_and_site(self):
        self.assertEqual(Queries(self.client, 2, root=self.root).list_watched_tasks()["taskIds"], [])
        c = self.enterContext(
            httpx.Client(base_url="https://other.invalid", transport=httpx.MockTransport(demo.respond))
        )
        self.assertFalse(Queries(c, 1, root=self.root).get_watch_history(7)["watched"])
        self.q.get_task_changes(7)
        self.q.unwatch_task(7, True)
        self.assertEqual(self.q.list_watched_tasks()["taskIds"], [])
        self.assertFalse(self.q.get_task_changes(7, False)["firstCheck"])

    def test_confirmation(self):
        for value in (False, 1, "true", None):
            for op in ["watch_task", "unwatch_task"]:
                self.assertIn("error", dispatch(self.q, op, dict(task_id=7, confirm=value)))
        self.assertIn(7, self.q.list_watched_tasks()["taskIds"])

    def test_incomplete(self):
        before = watchlist.load(self.q, 7)
        with patch.object(self.q, "get_task_full_context", return_value=dict(historyComplete=False)):
            self.assertFalse(self.q.check_watched_tasks(advance=True)["complete"])
        self.assertEqual(watchlist.load(self.q, 7), before)

    def test_permission_loss(self):
        import service

        with patch.object(
            self.q, "_snapshot", side_effect=service.AccessProblem("forbidden", "无权访问")
        ):
            result = self.q.check_watched_tasks(advance=True)
            self.assertFalse(result["complete"])
            self.assertNotIn("title", result["items"][0])
            self.assertIn("error", dispatch(self.q, "get_watch_history", dict(task_id=7)))
        with patch.object(
            self.q, "_snapshot", side_effect=service.AccessProblem("expired", "登录已过期")
        ):
            self.assertIn("error", dispatch(self.q, "check_watched_tasks", dict(advance=True)))

    def test_path_rejection(self):
        p = watchlist.folder(self.q) / "9.json"
        p.symlink_to(self.root / "outside")
        with self.assertRaises(Problem):
            self.q.watch_task(9, True)
        with self.assertRaises(Problem):
            self.q.unwatch_task(9, True)
        self.assertTrue(p.is_symlink())

    def test_history_size_and_pagination(self):
        before = watchlist.load(self.q, 7)
        before["events"] = [dict(at="sample", fields=["title"])] * 50
        before["base"]["fields"]["title"] = "changed"
        watchlist.save(self.q, before)
        self.q.watch_task(9, True)
        with patch("henubci_mcp.tasks.watchlist.PAGE", 1):
            r = self.q.check_watched_tasks(advance=True)
            self.assertEqual(r["nextOffset"], 1)
            self.assertEqual(self.q.check_watched_tasks(1)["items"][0]["taskId"], 9)
        self.assertEqual(len(self.q.get_watch_history(7)["events"]), 50)


class SessionTests(unittest.TestCase):
    def test_demo_search(self):
        s = DesktopSession(True)
        self.addCleanup(s.close)
        args = dict(task_ids=[7, 9], keyword="实验", ocr="off")
        result = s.run("search", args)
        self.assertEqual([i["taskId"] for i in result["matches"]], [7, 9])
        self.assertTrue(result["issues"])
        for h in result["matches"]:
            d = s.run(
                "locate",
                dict(h["arguments"], start=h["section"], position=h["offset"], keyword="实验", ocr="off"),
            )
            self.assertEqual(d["text"][d["start"] : d["start"] + 2], "实验")
        self.assertIn("arguments", s.run("detail", dict(task_id=7))["round"]["attachments"][0])
        with self.assertRaises(Problem):
            s.run("login", dict(origin="https://fixture.invalid", user="fake", password="fake"))

    def test_bridge_ownership(self):
        with tempfile.TemporaryDirectory() as root, chdir(root):
            one = DesktopSession()
            two = DesktopSession()
            q = demo.fixture()
            seen = []

            def response(req):
                seen.append(req.url.path)
                return httpx.Response(200)

            client = httpx.Client(
                base_url="https://fixture.invalid", transport=httpx.MockTransport(response)
            )
            client.cookies.set("fake", "FAKE")
            with (
                patch("henubci_mcp.ui.desktop_session.httpx.Client", return_value=client),
                patch("henubci_mcp.ui.desktop_session.login", return_value=q),
            ):
                args = dict(origin="https://fixture.invalid", user="mock", password="mock")
                try:
                    self.assertEqual(one.run("login", args)["state"], "connected")
                    self.assertEqual(args, {})
                    self.assertEqual(two.run("home", {})["state"], "connected")
                    with self.assertRaises(Problem):
                        two.run("logout", {})
                    with self.assertRaises(Problem):
                        two.start("https://fixture.invalid", "mock", "mock")
                    two.close()
                    self.assertTrue(one.call("get_connection_status")["connected"])
                finally:
                    one.close()
                    q.client.close()
                self.assertEqual(seen, ["/api/auth/sign-out"])
                self.assertFalse(Path(".personal.sock").exists())

    def test_cancelled_login(self):
        s = DesktopSession()
        with tempfile.TemporaryDirectory() as root, chdir(root):
            args = dict(origin="http://fixture.invalid", user="mock", password="mock")
            with self.assertRaises(Problem):
                s.run("login", args)
            self.assertFalse(args)
            self.assertIsNone(s.stack)
            self.assertFalse(Path(".personal.sock").exists())


class PersonalBriefingTests(unittest.TestCase):
    def setUp(self):
        self.q = demo.fixture()
        self.addCleanup(self.q.client.close)
        self.q.watch_task(7, True)

    def test_new_file_read_does_not_consume(self):
        original = self.q.get_task_full_context

        def with_file(*a, **k):
            d = original(*a, **k)
            d["round"]["attachments"].append(dict(id=demo.SECOND, name="new-private.txt"))
            return d

        with patch.object(self.q, "get_task_full_context", with_file):
            for _ in range(2):
                b = self.q.get_personal_briefing()
                self.assertEqual([x["name"] for x in b["newAttachments"]], ["new-private.txt"])
            self.assertEqual(
                self.q.check_watched_tasks(advance=True)["items"][0]["newAttachmentCount"], 1
            )
            self.assertEqual(self.q.get_personal_briefing()["newAttachments"], [])
        self.assertNotIn("new-private.txt", str(watchlist.load(self.q, 7)))

    def test_weekly_start_and_reopen(self):
        from datetime import datetime
        from henubci_mcp.tasks import workflows

        now = datetime(2026, 1, 5, 12, tzinfo=workflows.ZONE)
        r = {"outcome": "completed", "endedAt": "2026-01-04T16:00:00Z"}
        rows = [
            dict(createdAt=x, mine=True)
            for x in ["2026-01-04T15:59:59Z", "2026-01-04T16:00:00Z", "2026-01-05T08:01:00Z"]
        ]
        self.assertEqual(
            watchlist.progress(dict(rounds=[r, r], submissions=rows), now),
            dict(completed=True, submissions=1, mine=1),
        )

    def test_terminal_sections(self):
        from control_center import Center
        import io, contextlib

        display = Center(True)
        self.addCleanup(display.close)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            display.perform("b")
        for t in ("今日重点", "最近新增附件", "本周工作进度", "关注任务变化", "模拟数据", "规则建议"):
            self.assertIn(t, buf.getvalue())

        markers = ["📅 今日简报", "📋 网站工作台", "📌 今日重点", "🔔 关注任务变化",
                   "📂 最近新增附件", "📊 本周工作进度"]
        positions = [buf.getvalue().index(m) for m in markers]
        self.assertEqual(positions, sorted(positions))

    def test_terminal_fallback(self):
        from control_center import tag
        from unittest.mock import patch

        with patch("sys.stdout") as out:
            out.encoding = "gbk"
            self.assertEqual(tag("📌", "今日重点"), "今日重点")
