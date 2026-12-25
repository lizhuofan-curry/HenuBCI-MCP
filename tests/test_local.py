import asyncio, json, os, sys, threading, unittest
from pathlib import Path
import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from service import dispatch, Queries, today, Problem
from examples.demo import fixture, respond, FILE, SECOND, RESULT
from connect import Local,Handler,login,trusted_origin
from tempfile import TemporaryDirectory
from unittest.mock import patch
from datetime import timedelta

ORIGIN="https://fixture.invalid"
ROOT=Path(__file__).resolve().parents[1]
from examples.cases import cases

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
            shutil.copytree(ROOT/"henubci_mcp",Path(tmp)/"henubci_mcp",ignore=shutil.ignore_patterns("__pycache__"))
            for f in ("server.py","connect.py","service.py"):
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

    def test_login_retries_transient_transport_failure(self):
        attempts = 0

        def fake(request):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise httpx.ConnectError("temporary TLS reset", request=request)
            if request.url.path.endswith("/username"):
                return httpx.Response(200,headers={"Set-Cookie":"fixture=test; Path=/; Secure"})
            if request.url.path == "/api/students":
                return httpx.Response(200,json={"data":[{"id":1,"studentNo":"demo"}]})
            return respond(request)

        with httpx.Client(base_url=ORIGIN,transport=httpx.MockTransport(fake)) as client:
            q=login(client,"demo","test")
            self.assertEqual(q.me,1)
            self.assertEqual(attempts,4)

    def test_no_login_replay_after_possible_send(self):
        for fault in (httpx.ReadError, httpx.WriteError, httpx.ConnectError, 401, 429):
            posts = []

            def fake(request):
                if request.method == "POST":
                    posts.append(request.url.path)
                    if isinstance(fault, int):
                        return httpx.Response(fault)
                    if fault is httpx.ConnectError:
                        return httpx.Response(200, headers={"Set-Cookie": "fixture=test; Path=/; Secure"})
                raise fault("interrupted", request=request)

            with self.subTest(fault=fault), httpx.Client(
                base_url=ORIGIN, transport=httpx.MockTransport(fake)
            ) as client:
                with self.assertRaises(Problem):
                    login(client, "demo", "test")
                self.assertEqual(posts, ["/api/auth/sign-in/username"])

    def test_filters(self):
        q=fixture()
        self.assertEqual(q.get_my_schedule()["courses"][0]["name"],"示例课程")
        self.assertEqual(q.list_tasks("due")["tasks"],[])
        self.assertEqual(q.get_task_detail(7)["summary"][0]["title"],"模拟周报")
        self.assertEqual(q.list_notifications(keyword="无匹配")["messages"],[])
        self.assertEqual(q.find_common_free_time(today(),[2],120)["ranges"],[])

if __name__=="__main__":
    unittest.main()
