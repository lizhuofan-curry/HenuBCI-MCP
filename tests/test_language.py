import unittest
from datetime import date
from unittest.mock import Mock, patch
from henubci_mcp.tasks.language import parse_day, deadline_at, attendees
from service import dispatch, Queries
from server import make_server


class Natural(unittest.TestCase):
    def test_calendar(self):
        today = date(2026,12,27)
        self.assertEqual(parse_day("下周五", today), date(2027,1,1))
        self.assertEqual(parse_day("本周五", today), date(2026,12,25))
        self.assertEqual(deadline_at("下周五下午五点前",today),"2027-01-01T17:00:00+08:00")
        self.assertEqual(deadline_at("明天晚上八点半",today),"2026-12-28T20:30:00+08:00")
        self.assertEqual(deadline_at("后天 21:15",today),"2026-12-29T21:15:00+08:00")
        self.assertEqual(deadline_at("2027-01-01T15:00Z"),"2027-01-01T15:00:00+00:00")
        for bad in ["下周五五点", "晚上", "明天晚上", "下周五25:00","2026-02-30", "下周五上午13点","2026-12-26T17:00"]:
            with self.assertRaises(ValueError):
                deadline_at(bad,today)

    def test_matching(self):
        q = Mock(task_proposals=True)
        people = [dict(id=2,name="张三",studentNo="private"),dict(id=3,name="张三"),dict(id=4,name="李四")]
        groups = [dict(id=1,name="算法组",members=[dict(studentId=2)])]
        q._read.side_effect = lambda path, **kw: groups if path == "groups" else people
        self.assertEqual(attendees(q,[4],None,["算法组"]),[4,2])
        self.assertEqual(attendees(q,None,["李四"],["算法组"]),[4,2])
        with patch("henubci_mcp.tasks.operations.prepare",return_value={"state":"pending"}) as prepare:
            for key,value,reason in [("member_names","张三","ambiguous"),("group_names","算法","partial"),
                                     ("member_names","钱五","not_found")]:
                out=dispatch(q,"prepare_create_task",dict(title="模拟",description="模拟",**{key:[value]}))["data"]
                self.assertEqual(out["reason"],reason)
                self.assertNotIn("private",str(out))
                if value=="张三":
                    self.assertEqual(out["candidates"][0]["groups"],["算法组"])
            prepare.assert_not_called()
            out=dispatch(q,"prepare_create_task",dict(title="模拟",description="模拟",member_names=["李四"],
                         group_names=["算法组"],deadline="下周五下午五点"))["data"]
            self.assertEqual(out["state"],"pending")
            payload=prepare.call_args.kwargs["task"]
            self.assertEqual(payload["directIds"],[4])
            self.assertEqual(payload["groupIds"],[1])
            self.assertTrue(payload["deadline"].endswith("17:00:00+08:00"))
            result=dispatch(q,"find_common_free_time",dict(day="明天",member_names=["张三"]))
            self.assertEqual(result["data"]["reason"],"ambiguous")

    def test_compact(self):
        q=Mock()
        q._read.return_value={"todo":21,"rows":[dict(id=1,round_id=2,title="任务",deadline=None,
                                                    author_name="模拟",submission_id=4,status="todo",late=False)]}
        short=Queries.list_tasks(q,compact=True)
        self.assertEqual(short["nextOffset"],1)
        self.assertEqual(set(short["tasks"][0]),{"id","round_id","title","deadline"})
        self.assertIn("author_name", Queries.list_tasks(q)["tasks"][0])


class Hints(unittest.IsolatedAsyncioTestCase):
    async def test_complete(self):
        for opts in ({"tasks":True},{"demo":True},{"dynamic":True}):
            for tool in await make_server(**opts).list_tools():
                for attr in ("readOnlyHint","destructiveHint","idempotentHint"):
                    self.assertIs(type(getattr(tool.annotations,attr)),bool,tool.name)
