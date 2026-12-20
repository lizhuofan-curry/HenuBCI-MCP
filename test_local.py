import asyncio, json, os, sys, threading, unittest
from pathlib import Path
import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from service import dispatch, Queries, today, Problem
from demo import fixture, respond, FILE, SECOND, RESULT
from connect import Local,Handler,login,trusted_origin
from tempfile import TemporaryDirectory
from unittest.mock import patch
from datetime import timedelta

ORIGIN="https://fixture.invalid"
ROOT=Path(__file__).resolve().parent
def cases():
    ref={"task_id":7,"file_id":FILE}
    return {"get_daily_briefing":{}, "get_deadline_overview":{}, "get_task_timeline":{"task_id":7},
      "get_task_progress":{"task_id":7},"get_task_changes":{"task_id":7},
      "get_task_notifications":{"task_id":7},"search_all_attachments":{"task_ids":[7,9],"keyword":"实验"},
      "compare_attachments":{"left":ref,"right":{"task_id":9,"file_id":SECOND}},
      "get_work_history":{"start":str(today()),"end":str(today())},
      "get_work_record_detail":{"work_id":5},"get_week_schedule":{"week":1},
      "get_task_calendar":{},"get_weekly_activity":{"task_ids":[7]},
      "find_meeting_slots":{"member_ids":[2]},"plan_task_slots":{"task_ids":[7]},
      "diagnose_connection":{"client_tool_count":43}, "get_task_full_context":{"task_id":7},
      "search_tasks":{"keyword":"周报"}, "compare_task_versions":{"task_id":7,"left_id":1,"right_id":4},
      "read_attachment_text":{"task_id":7,"file_id":FILE},
      "search_attachment_content":{"task_id":7,"file_id":FILE,"keyword":"表格"},
      "get_cache_status":{}, "clear_preview_cache":{"confirm":True},
      "get_connection_status":{}, "get_current_user":{}, "list_task_attachments":{"task_id":7},
      "preview_attachment":{"task_id":7,"file_id":FILE},
      "download_attachment":{"task_id":7,"file_id":RESULT,"confirm_save":True},
      "get_my_dashboard":{}, "get_my_schedule":{"day":str(today())},
      "search_members":{"name":"测试"},"find_common_free_time":{"day":str(today()),"member_ids":[2]},
      "list_tasks":{}, "get_task_detail":{"task_id":7}, "get_task_attachment":{"task_id":7,"file_id":FILE}, "list_work_records":{},
      "list_notifications":{"unread":True},
      "watch_task":{"task_id":7,"confirm":True},"list_watched_tasks":{},
      "check_watched_tasks":{},"get_watch_history":{"task_id":7},
      "get_personal_briefing":{},"unwatch_task":{"task_id":7,"confirm":True}}

async def check(mode,verbose=False):
    args=[str(ROOT/"server.py")]
    if mode=="demo": args+=["--demo"]
    params=StdioServerParameters(command=sys.executable,args=args)
    async with stdio_client(params) as (r,w), ClientSession(r,w) as session:
        await session.initialize()
        tools=(await session.list_tools()).tools
        assert {t.name for t in tools}==set(cases())
        for t in tools:
            assert t.annotations.readOnlyHint == (t.name not in ("download_attachment", "preview_attachment","clear_preview_cache","get_task_changes","watch_task","unwatch_task","check_watched_tasks"))
            assert "self" not in t.inputSchema["properties"]
        for name,arguments in cases().items():
            result=await session.call_tool(name,arguments)
            assert not result.isError,(name,result.content)
            out=result.structuredContent
            assert out["source"]==("模拟数据" if mode=="demo" else "本人只读")
            assert "PRIVATE" not in str(out)
            assert out["result"]
            if verbose: print(name,json.dumps(out,ensure_ascii=False))
        preview = await session.call_tool("get_task_attachment", {"task_id":7, "file_id":RESULT})
        assert not preview.isError and preview.content[1].type=="image"
        assert preview.content[1].mimeType=="image/png"
        assert "image" not in preview.structuredContent["result"]
        for name,args in [("delete_task",{}),("get_task_detail",{"task_id":-1}),
            ("list_tasks",{"section":"admin"}),("search_members",{"name":"%"})]:
            assert (await session.call_tool(name,args)).isError

class Tests(unittest.TestCase):
    def test_origin(self):
        self.assertEqual(trusted_origin(ORIGIN+"/"), ORIGIN)
        for bad in ("http://example.org", "https://me@example.org", "https://example.org/api",
                    "https://example.org?token=x", "https://example.org#fragment", ""):
            with self.assertRaises(Problem):
                trusted_origin(bad)
    def test_stdio_demo(self):
        asyncio.run(check("demo"))
    def test_stdio_bridge(self):
        # Isolate the socket and scripts from any real login.
        import shutil
        with TemporaryDirectory(dir=ROOT) as tmp:
            for f in ("server.py","connect.py","service.py","local_files.py","document_reader.py","attachment_index.py","workflows.py","tool_metrics.py","watchlist.py","activity.py","planning.py","operations.py"):
                shutil.copy(ROOT/f,tmp)
            with patch.dict(globals(),ROOT=Path(tmp)):
                prev=os.getcwd()
                os.chdir(tmp)
                try:
                    with Local(".personal.sock",Handler) as server:
                        server.queries=fixture()
                        thread=threading.Thread(target=server.serve_forever,daemon=True)
                        thread.start()
                        try: asyncio.run(check("bridge"))
                        finally: server.shutdown();thread.join()
                finally: os.chdir(prev)
    def test_methods(self):
        requests=[]
        def capture(request):
            requests.append((request.method,request.url.path))
            return respond(request)
        with httpx.Client(base_url="https://fixture.invalid",transport=httpx.MockTransport(capture)) as client:
            q=Queries(client,1,root=self.enterContext(TemporaryDirectory()))
            for n,a in cases().items():self.assertIn("data",dispatch(q,n,a))
        self.assertEqual(set(requests),{("GET","/api/tasks/9/snapshot"),("GET","/api/task-files/"+SECOND),("GET","/api/tasks/search"),("GET","/api/task-files/"+RESULT),("GET","/api/tasks/7/snapshot"),("GET","/api/task-files/"+FILE),("GET","/api/my/workbench"),("GET","/api/students"),
            ("GET","/api/my/work/5"),("GET","/api/students/1/work"),("GET","/api/students/1/schedule"),
            ("POST","/api/notifications/search"),("POST","/api/availability/query")})
    def test_not_logged_in(self):
        from server import call_local
        with patch("server.SOCK","missing.sock"):
            self.assertEqual(call_local("get_connection_status",{})["data"]["state"],"disconnected")
            self.assertIn("error",call_local("get_my_dashboard",{}))
    def test_invalid_input(self):
        q=fixture()
        for name,args in [("get_my_schedule",{"day":today()-timedelta(days=8)}),
            ("list_work_records",{"student_id":2}), ("get_my_dashboard",{"url":"http://bad"}),
            ("list_tasks",{"section":"all"}),("list_notifications",{"before":0}),
            ("find_common_free_time",{"day":today(),"member_ids":[0]})]:
            self.assertIn("error",dispatch(q,name,args))
    def test_unavailable(self):
        for code in [401,403,404,405,500]:
            with httpx.Client(base_url=ORIGIN,transport=httpx.MockTransport(lambda r:httpx.Response(code,text="PRIVATE"))) as client:
                out=dispatch(Queries(client,1),"list_tasks",{})
                self.assertIn("error",out); self.assertNotIn("PRIVATE",str(out))
    def test_login_identity(self):
        def fake(request):
            if request.url.path.endswith("/username"):
                return httpx.Response(200,headers={"Set-Cookie":"fixture=test; Path=/; Secure"})
            return respond(request)
        with httpx.Client(base_url=ORIGIN,transport=httpx.MockTransport(fake)) as client:
            with self.assertRaises(Problem): login(client,"wrong","demo")
            with self.assertRaises(Problem): login(client,"PRIVATE","demo")
    def test_verified_login(self):
        def fake(request):
            if request.url.path.endswith("/username"):
                return httpx.Response(200,headers={"Set-Cookie":"fixture=test; Path=/; Secure"})
            if request.url.path=="/api/students":
                return httpx.Response(200,json={"data":[{"id":1,"studentNo":"demo"}]})
            return respond(request)
        with httpx.Client(base_url=ORIGIN,transport=httpx.MockTransport(fake)) as client:
            q=login(client,"demo","test")
            self.assertEqual(q.me,1)
            self.assertNotIn("PRIVATE",str(q.list_work_records()))
    def test_filters(self):
        q=fixture()
        self.assertEqual(q.get_my_schedule()["courses"][0]["name"],"示例课程")
        self.assertEqual(q.list_tasks("due")["tasks"],[])
        self.assertEqual(q.get_task_detail(7)["summary"][0]["title"],"模拟周报")
        self.assertEqual(q.list_notifications(keyword="无匹配")["messages"],[])
        self.assertEqual(q.find_common_free_time(today(),[2],120)["ranges"],[])

if __name__=="__main__":
    unittest.main()
