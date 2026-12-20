import asyncio
import json
import unittest
from unittest.mock import Mock
import httpx
from pydantic import ValidationError

from henubci import parse, BUSINESS
from henubci_mcp.tasks.approval import QUICK_ACTIONS
from henubci_mcp.tasks.interactive import QuickDecision, form_decision
from service import dispatch, Queries
from server import make_server


class PersonalTools(unittest.TestCase):
    def setUp(self):
        self.posts = []

        def respond(req):
            self.assertEqual(req.url.path, "/api/mcp/tasks")
            body = json.loads(req.content)
            self.assertEqual(body["method"], "prepare")
            self.posts.append(body["input"])
            return httpx.Response(
                200, json={"data": {"operationId": body["id"], "state": "pending"}}
            )

        client = httpx.Client(
            base_url="https://fixture.invalid", transport=httpx.MockTransport(respond)
        )
        self.addCleanup(client.close)
        self.query = Queries(client, 1)
        self.query.task_proposals = True
        self.work = dict(title="测试", description="模拟数据", status="paused")
        self.course = dict(
            name="模拟课程",
            semester_id=3,
            weekday=1,
            start_period=1,
            end_period=2,
            weeks=[3, 1],
        )

    def test_nine_previews_from_cli(self):
        for cmd in BUSINESS:
            args = [cmd]
            if cmd.endswith(("-edit", "-delete")):
                args.append("1")
            if cmd.endswith("-notices"):
                args += ["2", "3"]
            elif cmd == "workflow":
                args += [
                    "--steps",
                    json.dumps(
                        [
                            dict(action="work_create", record=self.work),
                            dict(action="course_create", course=self.course),
                        ]
                    ),
                ]
            elif not cmd.endswith("-delete"):
                args += (
                    ["--record", json.dumps(self.work)]
                    if cmd.startswith("work")
                    else ["--course", json.dumps(self.course)]
                )
            name, kw = parse(args)
            kw.pop("json")
            result = dispatch(self.query, BUSINESS[name], kw)
            self.assertEqual(result["data"]["state"], "pending", name)
        self.assertEqual(len(self.posts), 9)
        group = next(p for p in self.posts if p["action"] == "workflow")
        self.assertEqual(group["steps"][1]["course"]["weeks"], [1, 3])
        self.assertEqual(group["steps"][1]["course"]["semesterId"], 3)

    def test_reject_input_before_request(self):
        for tool, kw in [
            ("work-add", dict(record=self.work | {"owner": 1})),
            ("work-delete", dict(record_id=True)),
            ("read-notices", dict(ids=list(range(1, 52)))),
            ("course-add", dict(course=self.course | {"weeks": [1, 1]})),
            (
                "course-edit",
                dict(course_id=2, course=self.course | {"start_period": 4}),
            ),
            (
                "workflow",
                dict(steps=[dict(action="work_create", record=self.work)] * 9),
            ),
            ("workflow", dict(steps=[dict(action="workflow", steps=[])] * 2)),
            ("delete-notices", dict(ids=[3], confirm=True)),
        ]:
            self.assertIn("error", dispatch(self.query, BUSINESS[tool], kw))
        self.query.task_proposals = False
        self.assertIn(
            "error", dispatch(self.query, BUSINESS["work-add"], {"record": self.work})
        )
        self.assertFalse(self.posts)

    def test_trusted_channel_only(self):
        self.assertEqual(set(QUICK_ACTIONS), {"workCreate", "notificationsRead"})
        self.assertFalse(parse(["pair"])[1]["quick"])
        self.assertTrue(parse(["pair", "--quick"])[1]["quick"])
        for args in ({"approve": "true"}, {"approve": True, "suffix": "000000"}, {}):
            with self.assertRaises(ValidationError):
                QuickDecision.model_validate(args)
        for value in (True, False):
            ans = Mock(action="accept", data=QuickDecision(approve=value))
            self.assertEqual(
                form_decision(ans, "fixture", quick=True)[0],
                "accept" if value else "cancel",
            )

    def test_default_has_no_business_and_no_confirmation_flag(self):
        basic = asyncio.run(make_server().list_tools())
        full = asyncio.run(make_server(tasks=True).list_tools())
        self.assertEqual((len(basic), len(full)), (43, 83))
        self.assertTrue(set(BUSINESS.values()).isdisjoint(t.name for t in basic))
        for t in full:
            fields = set(t.inputSchema["properties"])
            self.assertFalse(fields & {"quick", "ticket", "approve", "suffix"})
            if t.name in BUSINESS.values():
                self.assertFalse(t.annotations.readOnlyHint)
