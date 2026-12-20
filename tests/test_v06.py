"""All cases run on in-memory HTTP responses and isolated temporary sessions."""
import unittest
from datetime import datetime, date, timedelta
from unittest.mock import patch
import json
import httpx
from examples import demo
from service import Queries, dispatch, TOOLS, Problem, today
from henubci_mcp.tasks.workflows import ZONE
from henubci_mcp.schedule.reports import render


class Plans(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.edit = lambda path, data: None
        def request(req):
            self.calls.append((req.method, req.url.path, json.loads(req.content or b'{}')))
            result = demo.respond(req)
            data = result.json()["data"]
            self.edit(req.url.path, data)
            return httpx.Response(200, json=dict(data=data))
        self.q = Queries(self.enterContext(httpx.Client(base_url="https://fixture.invalid",
                         transport=httpx.MockTransport(request))), 1)
        self.instant = datetime.combine(today(), datetime.min.time(), ZONE)
        self.enterContext(patch("henubci_mcp.schedule.planning.now", return_value=self.instant))

    def test_week(self):
        result = self.q.get_week_schedule(1)
        self.assertEqual(len(result['days']), 7)
        self.assertEqual(result['courseCount'], 1)
        self.assertIn("示例课程", render("get_week_schedule", result))
        self.assertNotIn("PRIVATE", str(result))
        self.assertEqual(self.q.get_week_schedule(2)['courseCount'], 0)
        self.assertEqual(self.q.get_week_schedule(day=today()),result)
        with self.assertRaises(Problem):
            self.q.get_week_schedule(21)
        with self.assertRaises(Problem):
            self.q.get_week_schedule(1,today())

    def test_schedule_integrity(self):
        self.edit = lambda p,d: d['member'].update(id=2) if p.endswith("/schedule") else None
        with self.assertRaises(Problem):
            self.q.get_week_schedule()

    def test_meetings(self):
        result = self.q.find_meeting_slots([1,2,2], minutes=90)
        self.assertEqual(result["memberCount"], 2)
        self.assertEqual(self.calls[-1][2]["studentIds"],[1,2])
        self.assertEqual(len(result["slots"]), 3)
        self.assertTrue(all(s['end']=='15:30' for s in result["slots"]))
        self.assertTrue(all(date.fromisoformat(s["day"]).weekday() < 5 for s in result["slots"]))
        self.assertFalse(self.q.find_meeting_slots([2], earliest="15:00")["slots"])
        self.assertFalse(self.q.find_meeting_slots([2], minutes=120)["slots"])
        self.assertNotIn("PRIVATE", str(result))
        with self.assertRaises(Problem):
            self.q.find_meeting_slots([1])

    def test_long_break_and_occupied(self):
        def lunch(_, d):
            d["periods"][-1].update(startTime="17:00",endTime="17:45")
        self.edit = lunch
        self.assertFalse(self.q.find_meeting_slots([2])["slots"])
        def gap(_, d):
            d["days"][0]["ranges"]=[dict(startPeriod=k,endPeriod=k) for k in (2,3)]
        self.edit = gap
        self.assertFalse(self.q.find_meeting_slots([2])["slots"])

    def test_partial_semester_and_identity(self):
        start = today() - timedelta(days=today().weekday()) + timedelta(days=139)
        result = self.q.find_meeting_slots([2],start=start,days=2)
        self.assertEqual(result["outsideSemester"],[str(start+timedelta(days=1))])
        self.assertFalse(result["complete"])
        self.edit = lambda p,d:d.update(members=[{"id":1}])
        with self.assertRaises(Problem):
            self.q.find_meeting_slots([2])

    def test_elapsed_time(self):
        with patch('henubci_mcp.schedule.planning.now', return_value=self.instant.replace(hour=15)):
            self.assertFalse(self.q.find_meeting_slots([2], days=1)["slots"])

    def test_calendar(self):
        with patch.object(self.q, "list_tasks", return_value=dict(
            total=25,nextOffset=20,tasks=[dict(id=1,deadline="2026-01-01T16:00:00Z"),
            dict(id=2,deadline="2026-01-02T16:00:00Z"),dict(id=3,deadline=None)])):
            x=self.q.get_task_calendar(date(2026,1,2),1)
            self.assertEqual([i['id'] for i in x["events"]],[1])
            self.assertEqual(x['undated'],[dict(id=3)])
            self.assertFalse(x['complete'])
            self.assertEqual(x['nextOffset'],20)

    def test_task_planning(self):
        def change(path,d):
            if "/9/" in path:
                d['members']=[dict(active=True,mine=True)]
                d['round']['deadline']=f"{today()}T14:50:00+08:00"
        self.edit=change
        plan=self.q.plan_task_slots([7,9,7],minutes=40)
        self.assertEqual([(i['taskId'],i['start']) for i in plan['proposals']],[(9,'14:00'),(7,'14:40')])
        plan=self.q.plan_task_slots([9],minutes=60)
        self.assertEqual(len(plan['unscheduled']),1)
        self.assertNotIn("PRIVATE",str(plan))
        self.edit=lambda p,d:None
        with self.assertRaises(Problem):
            self.q.plan_task_slots([9])

    def test_record_versions_isolated(self):
        d=self.q.get_work_record_detail(5)
        self.assertEqual(d['record']['revision'],2)
        self.assertNotIn('PRIVATE',str(d))
        self.assertEqual(len(self.q.get_work_record_detail(5)['observations']),1)
        self.edit=lambda p,d:d.update(revision=4,status="paused")
        changed=self.q.get_work_record_detail(5)
        self.assertEqual([r['revision'] for r in changed['observations']],[2,4])
        self.assertNotIn("description",str(changed["observations"]))
        self.assertFalse(Queries(self.q.client,1).work_seen)
        self.edit=lambda p,d:d.update(studentId=2)
        with self.assertRaises(Problem):
            self.q.get_work_record_detail(5)

    def test_work_history_scope(self):
        self.assertEqual(len(self.q.get_work_history(today(),today())["records"]),1)
        with self.assertRaises(Problem):
            self.q.get_work_history(today(),today()-timedelta(days=1))
        self.edit=lambda p,d:d["records"][0].update(studentId=2)
        with self.assertRaises(Problem):
            self.q.get_weekly_activity()

    def test_weekly(self):
        r=self.q.get_weekly_activity(date(2026,1,2),[7,7])
        self.assertTrue(r["complete"])
        self.assertEqual(r['counts']['submissions'],4)
        self.assertEqual(r['counts']['returned'],3)
        self.assertEqual(r['counts']['approved'],1)
        self.assertIn('成果 #4',r["draft"])
        self.assertNotIn("PRIVATE",str(r))
        self.assertTrue(all(method=="GET" for method,_,_ in self.calls))
        self.calls.clear()
        r=self.q.get_weekly_activity()
        self.assertIn("模拟工作",r["draft"])
        self.assertTrue(all(p.endswith("/work") for _,p,_ in self.calls))

    def test_reviews_separate_from_submission(self):
        def change(p,d):
            for s in d.get('submissions',[]):
                s.update(mine=s['id']==4,createdAt="2025-12-01T01:00:00Z")
        self.edit=change
        r=self.q.get_weekly_activity(date(2026,1,2),[7])
        self.assertEqual((r['counts']['submissions'],r['counts']['reviews']),(0,1))
        self.assertNotIn("模拟第3版",r["draft"])

    def test_pagination_scope(self):
        n=iter(range(1,6))
        def edit(_, d):
            i=next(n)
            d["records"][0]["id"]=i
            d['nextCursor']=str(i)
        self.edit=edit
        result=self.q.get_weekly_activity()
        self.assertFalse(result['complete'])
        self.assertEqual(result['remaining'][0]['cursor'],"4")
        self.assertIn("未读完",result["draft"])

    def test_invalid_inputs(self):
        for name,args in [('get_work_record_detail',{'work_id':5,'member_id':2}),
                          ('find_meeting_slots',dict(member_ids=[2],earliest='29:55')),
                          ('plan_task_slots',dict(task_ids=[1,2,3,4])),
                          ('get_week_schedule',dict(week=0)),
                          ('get_weekly_activity',dict(task_ids=[]))]:
            self.assertIn('error',dispatch(self.q,name,args))
        for action in ('create_task','assign_task','submit_task','review_task','complete_task'):
            self.assertNotIn(action,TOOLS)
        self.assertEqual(self.calls,[])

    def test_week_cutoff_and_truncated_submissions(self):
        def change(p,d):
            if "submissions" in d:
                d["submissions"] = [dict(d["submissions"][0],
                    createdAt="2026-01-04T15:59:59Z",reviewedAt="2026-01-04T16:00:00Z")]
                d["nextBefore"] = d["submissions"][0]["id"]
        self.edit=change
        first=self.q.get_weekly_activity(date(2026,1,4),[7])
        self.assertEqual((first["counts"]["submissions"],first["counts"]["reviews"]),(4,0))
        self.assertFalse(first["complete"])
        self.assertEqual(first["remaining"][0]["before"],1)
        second=self.q.get_weekly_activity(date(2026,1,5),[7])
        self.assertEqual((second["counts"]["submissions"],second["counts"]["reviews"]),(0,4))

    def test_forbidden_clears_observations(self):
        self.q.get_work_record_detail(5)
        self.assertTrue(self.q.work_seen)
        with patch.object(self.q.client, "request",return_value=httpx.Response(403)):
            result=dispatch(self.q,'get_work_record_detail',{'work_id':5})
        self.assertIn("error",result)
        self.assertFalse(self.q.work_seen)
        self.assertNotIn("模拟工作",str(result))

    def test_plan_expired_and_end_at_deadline(self):
        def change(p,d):
            if "round" in d:
                d["round"]["deadline"]=f"{today()}T15:00:00+08:00"
        self.edit=change
        self.assertEqual(self.q.plan_task_slots([7])["proposals"][0]["end"],"15:00")
        with patch('henubci_mcp.schedule.planning.now', return_value=self.instant.replace(hour=16)):
            self.assertEqual(self.q.plan_task_slots([7])['unscheduled'][0]['reason'],'已逾期')

    def test_terminal_weekly(self):
        import io
        from contextlib import redirect_stdout
        from control_center import Center
        center=Center(True)
        self.addCleanup(center.close)
        buf=io.StringIO()
        with redirect_stdout(buf):
            center.perform("w")
        self.assertIn("📑 个人周报草稿",buf.getvalue())
        self.assertIn("【模拟数据】",buf.getvalue())
        self.assertIn("工作 #5",buf.getvalue())

    def test_weekly_completion_requires_timestamp(self):
        def completed(p,d):
            d["records"][0].update(status="completed",completedAt=f"{today()}T00:00:00+08:00")
        self.edit=completed
        self.assertEqual(self.q.get_weekly_activity()["counts"]["completedWork"],1)

    def test_budget_does_not_return_false_free(self):
        with patch("henubci_mcp.schedule.planning.monotonic",side_effect=[0,41]):
            with self.assertRaises(Problem):
                self.q.find_meeting_slots([2])
        with patch("henubci_mcp.schedule.activity.monotonic",side_effect=[0,41]):
            with self.assertRaises(Problem):
                self.q.get_weekly_activity()
