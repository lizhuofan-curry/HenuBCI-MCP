"""Read back exactly what the member will see before publishing."""
import unittest

from henubci_mcp.tasks.operations import Actions
from henubci_mcp.tasks.summary import pending_summary


class AnnouncementSummary(unittest.TestCase):
    def test_invalid_audience_prompts_before_any_network_request(self):
        for inputs, field in [
            ({"group_names": ["一组"], "kind": "announcement"}, "group"),
            ({"kind": "announcement", "member_ids": [1, 2], "capacity": 1}, "capacity"),
            ({"member_ids": [1], "capacity": 1}, "capacity"),
        ]:
            with self.subTest(inputs=inputs):
                result = Actions().prepare_create_task("待核对", "模拟说明", **inputs)
                self.assertEqual(result["state"], "needs_input")
                self.assertEqual(result["field"], field)
                self.assertFalse(result["executed"])
                self.assertNotIn("operationId", result)

    def summary(self, *, capacity=None, members=(), direct=True):
        return pending_summary({
            "operationId": "12345678-1234-4321-8123-123456789abc",
            "action": "create", "chatExecution": direct,
            "chatExpiresAt": "2026-12-28T06:00:00Z",
            "expiresAt": "2026-12-28T06:03:00Z",
            "preview": {
                "task": {"kind": "announcement", "title": "整理会议记录",
                         "description": "第一段\n" + "文" * 200 + "全文末尾",
                         "delivery": "individual", "capacity": capacity,
                         "deadline": None},
                "members": list(members), "notifyCount": len(members),
            },
        })

    def test_open_announcement_is_not_a_task_for_zero_people(self):
        text = self.summary(capacity=2)
        for part in ("发布公告", "全文末尾", "未预先指定成员", "开放领取", "总人数上限 2 人",
                     "预计通知 0 人", "14:00:00 北京时间", "14:03:00 北京时间",
                     "确认（立即发布）", "拒绝（作废）", "暂缓（保留至到期）"):
            self.assertIn(part, text)
        self.assertNotIn("涉及 0 人", text)
        self.assertNotIn("12345678-", text)

    def test_preselected_members_and_limit_are_distinct(self):
        member = {"name": "模拟乙", "id": 2}
        text = self.summary(capacity=1, members=[member])
        self.assertIn("预先加入 模拟乙", text)
        self.assertIn("已占满名额", text)
        self.assertNotIn("开放领取", text)
        self.assertIn("不限人数", self.summary(members=[member]))

    def test_independent_review_has_no_inline_publish_prompt(self):
        text = self.summary(direct=False)
        self.assertIn("确认页", text)
        self.assertNotIn("立即发布", text)
