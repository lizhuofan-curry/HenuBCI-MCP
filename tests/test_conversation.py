"""Verify the actual MCP text and the machine-readable result without a live account."""
from datetime import date
import unittest
from unittest.mock import Mock, patch

from mcp.shared.memory import create_connected_server_and_client_session

from henubci_mcp.guides import welcome
from henubci_mcp.remote_catalog import BASIC, QUERIES
from henubci_mcp.tasks.language import deadline_at, resolve
from henubci_mcp.tasks.presentation import readable
from henubci_mcp.tasks.summary import pending_summary
from server import make_server
from service import dispatch


class Conversation(unittest.IsolatedAsyncioTestCase):
    async def test_client_sees_summary_and_keeps_structured_results(self):
        server = make_server(demo=True)
        async with create_connected_server_and_client_session(server._mcp_server) as client:
            guide = await client.read_resource("henubci://guide/start-here")
            self.assertIn("模拟数据", guide.contents[0].text)
            for name, args, expected in (
                ("get_my_schedule", {"day": "今天"}, "示例课程 · 示例教室"),
                ("get_my_dashboard", {}, "待交"),
                ("get_daily_briefing", {}, "今日简报"),
                ("get_week_schedule", {}, "示例课程 · 示例教室"),
                ("list_tasks", {"section": "待办"}, "模拟周报"),
                ("find_meeting_slots", {"member_ids": [2]}, "尚未核对其他安排或发送邀请"),
            ):
                reply = await client.call_tool(name, args)
                self.assertFalse(reply.isError, reply.content)
                text = reply.content[0].text
                self.assertTrue(text.startswith("🧪 模拟数据"), text)
                self.assertIn(expected, text)
                self.assertNotIn(name, text)
                self.assertNotIn("round_id", text)
                self.assertNotIn('{"', text)
                if name in ("get_daily_briefing", "get_my_schedule", "get_week_schedule"):
                    self.assertIn("示例教室",text)
                if name == "list_tasks":
                    self.assertEqual(reply.structuredContent["result"]["tasks"][0]["id"], 7)
                    self.assertIn("未返回截止时间", text)

    async def test_aliases_and_unknown_section(self):
        server = make_server(demo=True)
        async with create_connected_server_and_client_session(server._mcp_server) as client:
            for alias, key in [("临期","due"), ("待验收","review"), ("待交","todo"), ("todo","todo")]:
                reply = await client.call_tool("list_tasks", {"section":alias})
                self.assertEqual(reply.structuredContent["result"]["section"],key)
            self.assertTrue((await client.call_tool("list_tasks", {"section":"任意"})).isError)

    def test_scoped_examples(self):
        basic = welcome(BASIC, remote=True)
        self.assertIn("当前仅可查询", basic)
        self.assertEqual(basic.count("\n- "), 2)
        self.assertNotIn("共同无课", basic)
        work = welcome(BASIC | QUERIES, remote=True)
        self.assertIn("共同无课", work)
        self.assertNotIn("准备一份", work)
        self.assertNotIn("get_", work)
        self.assertIn("准备一份", welcome({"prepare_create_task"}, previews=True))

    def test_page_and_deadline_distinctions(self):
        data = {"section":"todo","total":5,"nextOffset":3,"tasks":[
            {"title":"A\n**标题**","deadline":"2026-12-31T17:00:00Z"},
            {"title":"B","deadline":None,"returned":True}, {"title":"C"}]}
        text = readable("list_tasks",data,{})
        for part in (r"A \*\*标题\*\*", "2027-01-01 01:00", "未设截止时间", "已退回",
                     "未返回截止时间", "还有下一页"):
            self.assertIn(part,text)
        self.assertIsNone(readable("get_operation_status",{"state":"done"},{}))

    def test_local_and_gateway_course_fields(self):
        for key in ("finish","end"):
            data = {"day":"2026-12-25","courses":[{"title":"实验","start":"08:00",key:"09:00"}]}
            text = readable("get_today_courses",data,{})
            self.assertIn("08:00–09:00",text)
            self.assertIn("未提供地点",text)
        data["courses"] = []
        self.assertIn("本页",readable("get_today_courses",data,{"offset":20}))
        self.assertNotIn("全天有空",readable("get_today_courses",data,{}))
        with self.assertRaises(ValueError):
            readable("get_today_courses",dict(data,courses=None),{})

    def test_resolution_by_visible_group_only(self):
        api = Mock()
        api._read.side_effect = [[{"name":"小林","id":i,"studentNo":"private"} for i in (9,16)],
                                 [{"name":"算法组","members":[{"studentId":9}]}]]
        out = resolve(api, "member", ["小林"])
        text = readable("prepare_create_task",out,{})
        self.assertIn("小林（算法组）",text)
        self.assertIn("哪一位",text)
        self.assertNotIn("private",str(out))
        self.assertNotIn("16",text)
        self.assertEqual(out["candidates"][1]["id"],16)

    def test_chinese_times(self):
        today = date(2026,12,27)
        for word, expected in [("下礼拜五下午五点一刻","2027-01-01T17:15"),
                               ("今晚八点三刻","2026-12-27T20:45"),
                               ("明早九点整","2026-12-28T09:00"),
                               ("明天上午十点零五分","2026-12-28T10:05"),
                               ("今晚上九点二十五分","2026-12-27T21:25")]:
            self.assertEqual(deadline_at(word,today),expected+":00+08:00")

    def test_ambiguous_deadline_does_not_prepare(self):
        with patch("henubci_mcp.tasks.operations.prepare") as prepare:
            for word in ("今晚","下周五五点","今晚两点","明早九点六十分"):
                result = dispatch(Mock(task_proposals=True), "prepare_create_task",
                                  dict(title="A",description="B",member_ids=[9],deadline=word))
                self.assertIn("未生成草稿",result["error"])
            prepare.assert_not_called()

    def test_chat_decision_needs_grant_and_names(self):
        data = dict(operationId="test123456",action="create",preview={"task":{
            "members":[{"id":99,"name":"小陈"}],"personalAssignments":[{"studentId":99,"description":"整理"}]}})
        self.assertNotIn("立即发布",pending_summary(data))
        text = pending_summary(dict(data,chatExecution=True,chatExpiresAt="2026-12-25T02:00Z"))
        self.assertIn("分工 小陈 · 整理",text)
        self.assertNotIn("#99",text)
        self.assertIn("\n✅ 确认（立即发布）\n❌ 拒绝",text)
