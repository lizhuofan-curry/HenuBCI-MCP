from datetime import date
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from tools import versions
from henubci_mcp.runtime import updates
from henubci_mcp.tasks.coordination import delivery, knowledge, report, Problem


class CoordinationTests(TestCase):
    def test_stale_or_closed_cannot_suggest_or_reveal(self):
        a = dict(taskId=7, roundId=2, round=2, revision=4, delivery="shared", canReview=True,
                 canSubmit=True, pending=[dict(id=5, version=1, status="pending")])
        for state, stage in [("active", "refresh_roster"), ("completed", "closed"), ("cancelled", "closed")]:
            with patch("henubci_mcp.tasks.operations.send", return_value=dict(a, status=state, rosterCurrent=False)):
                out = delivery(None, 7)
                self.assertEqual(out["stage"], stage)
                self.assertFalse(out["facts"]["reviewable"] or out["suggestions"] or out["draftCreated"])
        with patch("henubci_mcp.tasks.operations.send", return_value=dict(a, status="active", rosterCurrent=True)):
            self.assertEqual(delivery(None, 7)["facts"]["reviewable"], [dict(submissionId=5,version=1)])
            a["pending"] *= 2
            with self.assertRaises(Problem):
                delivery(None, 7)

    def test_citations_are_scoped_and_resumable(self):
        q = Mock()
        q._snapshot.return_value = {"round":dict(id=3, number=2, title="实验", description="其它")}
        hit = dict(taskId=7, fileId=4, section=6, arguments=dict(task_id=7,file_id=4))
        q.search_all_attachments.return_value = dict(matches=[hit], issues=["未读"], next="cursor", complete=False)
        data = knowledge(q, "实验", [7,7], None, "off")
        self.assertEqual(data["related"], [dict(taskId=7, citations=[1,2])])
        self.assertEqual(data["sources"][1]["arguments"]["start"], 6)
        self.assertFalse(data["complete"])
        self.assertEqual(len(knowledge(q, "实验", [7], "cursor", "off")["sources"]), 1)
        q._snapshot.assert_called_once()
        hit["arguments"]["task_id"] = 8
        with self.assertRaises(Problem):
            knowledge(q, "实验", [7], "cursor", "off")

    def test_task_scope_and_leap_month(self):
        with self.assertRaises(Problem):
            report(None, date(2024,2,5), "month", "team", None)
        with patch("henubci_mcp.schedule.activity.submission_events", return_value=([], 123)) as fetch:
            result = report(None, date(2024,2,5), "month", "team", [7,7])
            fetch.assert_called_once()
            self.assertEqual((result["start"], result["end"]), ("2024-02-01","2024-02-29"))
            self.assertEqual(result["remaining"][0]["before"],123)
            self.assertFalse(result["complete"] or result["published"])


class VersionTests(TestCase):
    def setUp(self):
        parent = TemporaryDirectory()
        self.addCleanup(parent.cleanup)
        self.root = Path(parent.name).resolve()
        for name, v in [("old","0.10.0.dev5"), ("new","0.11.0.dev1")]:
            target = self.root/name
            target.mkdir(mode=0o700)
            py = target/".venv/bin/python"
            py.parent.mkdir(parents=True)
            py.symlink_to(sys.executable)
            for path in updates.MODERN_FILES | updates.V11_FILES | {"server.py", "connect.py"}:
                (target/path).parent.mkdir(exist_ok=True,parents=True)
                (target/path).touch()
            (target/"service.py").write_text(f'VERSION = "{v}"')
            for filename, header in [("uv.lock","[[package]]"), ("pyproject.toml","[project]")]:
                (target/filename).write_text(header + f'\nname="henubci-mcp"\nversion="{v}"')
        versions.select(self.root, "init", "old")

    def test_failed_switch_keeps_original(self):
        before = (self.root/".henubci-versions.json").read_bytes()
        (self.root/"link").symlink_to(self.root/"new")
        (self.root/"new/tools/versions.py").unlink()
        for bad in ("link", "../old", "new"):
            with self.assertRaises(Problem):
                versions.select(self.root,"switch",bad)
        self.assertEqual((self.root/".henubci-versions.json").read_bytes(),before)

    def test_rollback_can_recover_broken_current(self):
        versions.select(self.root,"switch","new")
        (self.root/"new/service.py").write_text("broken")
        with self.assertRaises(Problem):
            versions.select(self.root,"serve")
        versions.select(self.root,"rollback")
        self.assertEqual(versions.select(self.root,"run"), self.root/"old")

    def test_busy_and_drifted_old_cannot_be_selected(self):
        busy = self.root/"old/.approval.sock"
        busy.touch()
        with self.assertRaises(Problem):
            versions.select(self.root,"switch","new")
        busy.unlink()
        versions.select(self.root,"switch","new")
        (self.root/"old/connect.py").write_text("unexpected")
        with self.assertRaises(Problem):
            versions.select(self.root,"rollback")
        self.assertEqual(versions.select(self.root,"run"), self.root/"new")


class DesktopWheelTests(TestCase):
    def test_only_named_locked_wheel(self):
        import hashlib
        from tools.desktop_wheel import requirement
        with TemporaryDirectory() as d:
            wheel = Path(d)/"sample.whl"
            wheel.write_bytes(b"fixture")
            sha = "sha256:"+hashlib.sha256(wheel.read_bytes()).hexdigest()
            lock = {"package":[{"name":"pyside6-essentials","wheels":[{"url":"https://example.invalid/sample.whl","hash":sha}]}]}
            self.assertIn(wheel.as_uri(), requirement(lock,wheel))
            wheel.write_bytes(b"mismatch")
            with self.assertRaises(ValueError):
                requirement(lock,wheel)
            with self.assertRaises(ValueError):
                requirement(lock,wheel.with_name("different.whl"))
