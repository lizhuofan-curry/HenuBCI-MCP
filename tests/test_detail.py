"""Read-only task snapshot and file access regression tests, all data synthetic."""
from unittest import TestCase
import httpx
from examples.demo import FILE, RESULT, fixture, respond
from service import Queries, dispatch


class TaskTests(TestCase):
    def query(self, handler):
        client = httpx.Client(base_url="https://fixture.invalid",transport=httpx.MockTransport(handler))
        self.addCleanup(client.close)
        return Queries(client, 1)

    def test_history(self):
        q = fixture()
        self.addCleanup(q.client.close)
        d = q.get_task_detail(7)
        self.assertEqual(d["round"]["description"], "提交本周实验记录")
        self.assertEqual(d["round"]["number"], 2)
        self.assertEqual(d["executors"][0]["name"], "测试同学")
        self.assertFalse(d["formerExecutors"][0]["active"])
        self.assertEqual(d["submissions"][0]["createdAt"], "2026-01-02T00:20:00+08:00")
        self.assertEqual([s["version"] for s in d["submissions"]], [4,3,2])
        self.assertEqual(d["submissions"][0]["feedback"], "已核验")
        self.assertEqual(d["submissions"][1]["status"], "returned")
        self.assertEqual(q.get_task_detail(7, round_id=8)["submissions"], [])
        self.assertEqual(q.get_task_detail(7, round_id=6)["round"]["number"], 1)
        last = q.get_task_detail(7, before=d["nextBefore"])
        self.assertEqual(last["submissions"][0]["version"],1)
        self.assertIsNone(last["nextBefore"])
        self.assertNotIn("PRIVATE", str(d))

    def test_no_fallback(self):
        for code in (401,403,404,405,500):
            paths = []
            def missing(req):
                paths.append(req.url.path)
                return httpx.Response(code,text="PRIVATE")
            result = dispatch(self.query(missing),"get_task_detail",{"task_id":7})
            self.assertIn("error",result)
            self.assertNotIn("PRIVATE",str(result))
            self.assertEqual(paths,["/api/tasks/7/snapshot"])

    def test_only_referenced_attachments(self):
        paths = []
        def capture(req):
            paths.append(req.url.path)
            return respond(req)
        q = self.query(capture)
        for args in [dict(file_id="../file"),dict(file_id=RESULT,round_id=8),
                     dict(file_id=RESULT,before=2),dict(file_id=FILE,round_id=999),
                     dict(file_id=FILE, url="https://other.invalid"),dict(file_id=FILE,page=0)]:
            self.assertIn("error", dispatch(q,"get_task_attachment",dict(task_id=7,**args)))
        self.assertEqual(set(paths),{"/api/tasks/7/snapshot"})

    def test_expired_file_and_redirect(self):
        for code in (401,403,404,302):
            def expired(req):
                if req.url.path.endswith("/snapshot"):
                    return respond(req)
                return httpx.Response(code,text="PRIVATE",headers={"location":"https://other.invalid/"})
            out = dispatch(self.query(expired),"get_task_attachment",dict(task_id=7,file_id=FILE))
            self.assertIn("error",out)
            self.assertNotIn("PRIVATE",str(out))

    def test_unsupported_download_and_paged_text(self):
        data = ("文"*12000+"末尾").encode()
        def handler(req):
            if req.url.path.endswith("/snapshot"):
                body=respond(req).json()
                body["data"]["round"]["attachments"][0].update(size=len(data),name="样例.csv")
                body["data"]["submissions"][0]["attachments"][0].update(name="报告.docx")
                return httpx.Response(200,json=body)
            self.assertEqual(req.url.path,"/api/task-files/"+FILE)
            return httpx.Response(200,content=data,headers={"content-type":"application/octet-stream"})
        q=self.query(handler)
        first=q.get_task_attachment(7,FILE)
        self.assertEqual(first["text"],"文"*12000)
        last=q.get_task_attachment(7,FILE,text_offset=first["nextTextOffset"])
        self.assertEqual(last["text"],"末尾")
        self.assertIsNone(last["nextTextOffset"])
        self.assertEqual(q.get_task_attachment(7,RESULT)["file"]["downloadUrl"],
                         "https://fixture.invalid/api/task-files/"+RESULT)

    def test_pdf_page_and_legacy_preview(self):
        def handler(req):
            if req.url.path.endswith("/snapshot"):
                body=respond(req).json()
                body["data"]["round"]["attachments"][0].update(name="示例.pdf")
                return httpx.Response(200,json=body)
            self.assertEqual(req.url.params["preview"],"1")
            if req.url.params["page"]=="2":
                return httpx.Response(200,content=b"\xff\xd8\xff\xd9",
                    headers={"content-type":"image/jpeg","x-pdf-pages":"3"})
            return httpx.Response(200,content=b"%PDF-mock",headers={"content-type":"application/pdf"})
        q=self.query(handler)
        self.assertIn("notice",q.get_task_attachment(7,FILE))
        out=q.get_task_attachment(7,FILE,page=2)
        self.assertEqual((out["page"],out["totalPages"],out["image"]["mimeType"]),(2,3,"image/jpeg"))
