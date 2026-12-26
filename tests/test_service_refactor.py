"""Unit tests for the service.py facade refactor, summary mode, and packaging allowlists."""
import inspect
import json
from pathlib import Path
import re
from typing import get_args, get_origin
from unittest import TestCase

import httpx
from pydantic.fields import FieldInfo

from examples.demo import fixture, respond
from henubci_mcp.queries import (
    AttachmentsMixin,
    BriefingMixin,
    ScheduleMixin,
    TasksMixin,
)
from henubci_mcp.runtime import updates
import service
from service import Queries, TOOLS, dispatch


class ServiceRefactorTests(TestCase):
    def setUp(self):
        self.q = fixture()
        self.addCleanup(self.q.client.close)

    def test_facade_exports_and_mixin_inheritance(self):
        self.assertEqual(len(TOOLS), 45)
        for mixin in (ScheduleMixin, TasksMixin, AttachmentsMixin, BriefingMixin):
            self.assertTrue(issubclass(Queries, mixin))
        for symbol in (
            "Queries",
            "TOOLS",
            "dispatch",
            "connection",
            "diagnostics",
            "VERSION",
            "today",
            "fields",
            "FileId",
            "ID",
            "AccessProblem",
            "Problem",
        ):
            self.assertTrue(hasattr(service, symbol), f"Missing export: {symbol}")

    def test_expired_message_uses_launchers_path(self):
        client = self.enterContext(
            httpx.Client(
                base_url="https://fixture.invalid",
                transport=httpx.MockTransport(lambda req: httpx.Response(401, text="expired")),
            )
        )
        q = Queries(client, 1)
        status = q.get_connection_status()
        self.assertEqual(status["state"], "expired")
        self.assertIn("launchers/登录.command", status["message"])

    def test_task_detail_summary_vs_full(self):
        full = self.q.get_task_detail(7)
        full_explicit = self.q.get_task_detail(7, detail="full")
        summary = self.q.get_task_detail(7, detail="summary")

        self.assertEqual(full, full_explicit)
        self.assertEqual(summary["detail"], "summary")
        self.assertNotIn("scope", summary)
        self.assertNotIn("formerExecutors", summary)
        self.assertIn("formerExecutorCount", summary)

        # Summary strips downloadUrl / previewUrl from round and submission attachments.
        for att in summary["round"]["attachments"]:
            self.assertNotIn("downloadUrl", att)
            self.assertNotIn("previewUrl", att)
            self.assertIn("id", att)
            self.assertIn("name", att)
        for sub in summary["submissions"]:
            for att in sub["attachments"]:
                self.assertNotIn("downloadUrl", att)
                self.assertNotIn("previewUrl", att)

        full_bytes = len(json.dumps(full, ensure_ascii=False).encode())
        summary_bytes = len(json.dumps(summary, ensure_ascii=False).encode())
        self.assertLess(summary_bytes, full_bytes)

        # Invalid detail mode is rejected via dispatch.
        bad = dispatch(self.q, "get_task_detail", {"task_id": 7, "detail": "verbose"})
        self.assertIn("error", bad)

    def test_task_detail_summary_truncates_long_description(self):
        long_desc = "长任务描述" * 200

        def handler(req):
            if req.url.path.endswith("/snapshot"):
                body = respond(req).json()
                body["data"]["round"]["description"] = long_desc
                return httpx.Response(200, json=body)
            return respond(req)

        client = self.enterContext(
            httpx.Client(
                base_url="https://fixture.invalid",
                transport=httpx.MockTransport(handler),
            )
        )
        q = Queries(client, 1)
        summary = q.get_task_detail(7, detail="summary")
        self.assertTrue(summary["round"]["descriptionTruncated"])
        self.assertLess(len(summary["round"]["description"]), len(long_desc))

    def test_briefings_summary_vs_full(self):
        daily_full = self.q.get_daily_briefing()
        daily_summary = self.q.get_daily_briefing(detail="summary")
        self.assertEqual(daily_summary["detail"], "summary")
        self.assertNotIn("scope", daily_summary)
        self.assertNotIn("scope", daily_summary["deadlines"])
        self.assertNotIn("scope", daily_summary["unreadByTask"])
        self.assertLess(
            len(json.dumps(daily_summary, ensure_ascii=False).encode()),
            len(json.dumps(daily_full, ensure_ascii=False).encode()),
        )

        # Also test personal briefing with a watched task.
        self.q.watch_task(7, True)
        personal_full = self.q.get_personal_briefing()
        personal_summary = self.q.get_personal_briefing(detail="summary")
        self.assertEqual(personal_summary["detail"], "summary")
        self.assertNotIn("sources", personal_summary)
        self.assertNotIn("scope", personal_summary)
        self.assertNotIn("scope", personal_summary["weekly"])
        self.assertLess(
            len(json.dumps(personal_summary, ensure_ascii=False).encode()),
            len(json.dumps(personal_full, ensure_ascii=False).encode()),
        )

    def test_key_tools_have_field_descriptions(self):
        targets = {
            "get_my_schedule": ["day"],
            "get_week_schedule": ["week", "day"],
            "find_common_free_time": ["day", "basis"],
            "find_meeting_slots": ["basis", "minutes"],
            "get_task_detail": ["task_id", "detail"],
            "get_daily_briefing": ["detail"],
            "get_personal_briefing": ["offset", "detail"],
        }
        for tool_name, params in targets.items():
            sig = inspect.signature(getattr(Queries, tool_name))
            for param in params:
                ann = sig.parameters[param].annotation
                # Unwrap Optional/Union if needed to locate Annotated[..., Field(description=...)]
                candidates = [ann]
                if get_origin(ann) is not None:
                    candidates.extend(get_args(ann))
                found_desc = False
                for item in candidates:
                    for meta in get_args(item)[1:] if get_args(item) else ():
                        if isinstance(meta, FieldInfo) and meta.description:
                            found_desc = True
                self.assertTrue(
                    found_desc,
                    f"{tool_name}.{param} should carry a non-empty Field(description=...)",
                )

    def test_updates_and_release_build_allow_queries_subpackage(self):
        for path in (
            "henubci_mcp/queries/__init__.py",
            "henubci_mcp/queries/_common.py",
            "henubci_mcp/queries/schedule.py",
            "henubci_mcp/queries/tasks.py",
            "henubci_mcp/queries/attachments.py",
            "henubci_mcp/queries/briefing.py",
        ):
            self.assertTrue(updates.allowed(path), f"updates.allowed rejected {path}")

        build_src = (Path(__file__).resolve().parents[1] / "scripts/release/build.py").read_text()
        match = re.search(r'r"(\(\?:henubci_mcp[^"]+)"', build_src)
        self.assertIsNotNone(match)
        pattern = match.group(1)
        self.assertIsNotNone(re.fullmatch(pattern, "henubci_mcp/queries/tasks.py"))
