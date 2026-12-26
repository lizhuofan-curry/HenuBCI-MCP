"""Local synthetic regression tests for the v0.3 tools."""
from io import BytesIO
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile
import httpx

from examples.demo import FILE, TEXT, fixture, respond
from henubci_mcp.attachments.document_reader import read_document
from henubci_mcp.attachments.local_files import Problem, TTL
from service import Queries, TOOLS, diagnostics, dispatch

ARGS = dict(task_id=7,file_id=FILE)


class V03Tests(TestCase):
    def setUp(self):
        self.q = fixture()
        self.addCleanup(self.q.client.close)

    def custom(self, handler):
        client = self.enterContext(httpx.Client(base_url="https://fixture.invalid",transport=httpx.MockTransport(handler)))
        return Queries(client,1,root=self.q.files.root)

    def test_diagnostic_versions(self):
        data = self.q.diagnose_connection(8)
        self.assertEqual(data["registeredTools"],45)
        self.assertEqual(len(data["advice"]),1)
        self.assertNotIn("模拟成员",str(data))
        self.assertFalse(self.q.diagnose_connection(len(TOOLS))["advice"])
        self.assertIn("重启",str(diagnostics(dict(version="0.2.0",connected=True))))
        self.assertNotIn("重启",str(diagnostics(dict(version=None,connected=False))))
        from tools.console import labels
        self.assertEqual(labels.keys(),TOOLS.keys())

    def test_member_search(self):
        ok = dispatch(self.q,"search_tasks",dict(keyword="周报",publisher="模拟",status="active",
                                                start="2026-01-02",end="2026-01-02"))["data"]
        self.assertEqual(ok["tasks"][0]["createdAt"],"2026-01-02T00:10:00+08:00")
        self.assertNotIn("PRIVATE",str(ok))
        for arg in [dict(keyword="其他"),dict(status="cancelled"),dict(before=7),dict(publisher="不匹配")]:
            self.assertFalse(self.q.search_tasks(**arg)["tasks"])
        for arg in [dict(keyword="  "),dict(status="bad"),dict(start="2026-04-31"),
                    dict(start="2026-04-01",end="2026-03-01")]:
            self.assertIn("error",dispatch(self.q,"search_tasks",arg))

    def test_search_no_legacy_fallback(self):
        requests = []
        def handler(req):
            requests.append((req.method,req.url.path))
            return httpx.Response(404)
        with self.assertRaisesRegex(Problem,"只读接口"):
            self.custom(handler).search_tasks()
        self.assertEqual(requests,[("GET","/api/tasks/search")])

    def test_rounds_and_pages(self):
        context = self.q.get_task_full_context(7)
        self.assertTrue(context["complete"])
        self.assertEqual([s["id"] for s in context["submissions"]],[4,3,2,1])
        old = context["previousRounds"][0]
        self.assertEqual(old["round"]["attachments"][0]["arguments"],dict(ARGS,round_id=6))
        self.assertNotIn("PRIVATE",str(context))
        first = self.q.get_task_full_context(7,max_pages=1)
        self.assertFalse(first["complete"])
        last = self.q.get_task_full_context(7,before=first["nextBefore"])
        self.assertTrue(last["historyComplete"])
        self.assertFalse(last["complete"])
        self.assertEqual(last["submissions"][0]["id"],1)
        self.assertEqual(self.q.get_task_full_context(7,round_id=8)["submissions"],[])

    def test_bad_cursor(self):
        def handler(req):
            data = respond(req).json()
            data["data"]["nextBefore"]=3
            return httpx.Response(200,json=data)
        with self.assertRaisesRegex(Problem,"游标"):
            self.custom(handler).get_task_full_context(7)

    def test_compare(self):
        out = self.q.compare_task_versions(7,1,4)
        self.assertIn("+模拟第4版",out["changes"]["body"]["diff"])
        self.assertIn("feedback",out["changes"])
        self.assertEqual(out["added"][0]["name"],"结果.png")
        self.assertIn("title",self.q.compare_task_versions(7,6,8,"round")["changes"])
        for pair in [(1,1),(1,99)]:
            with self.assertRaises(Problem):
                self.q.compare_task_versions(7,*pair)

    def test_recheck_and_reuse(self):
        calls = []
        def handler(req):
            calls.append(req.url.path)
            if denied:
                return httpx.Response(403)
            return respond(req)
        denied = False
        q = self.custom(handler)
        old = Path(q.preview_attachment(**ARGS)["localPath"])
        self.assertTrue(q.preview_attachment(**ARGS)["reused"])
        self.assertEqual(q.read_attachment_text(**ARGS)["sections"][0]["text"],TEXT.decode())
        self.assertEqual(q.search_attachment_content(**ARGS,keyword="实验")["matches"][0]["label"],"正文")
        self.assertEqual(calls.count("/api/tasks/7/snapshot"),4)
        self.assertEqual(calls.count("/api/task-files/"+FILE),1)
        old.write_bytes(b"x"*len(TEXT))
        newer = Path(q.preview_attachment(**ARGS)["localPath"])
        self.assertNotEqual(old,newer)
        self.assertEqual(newer.read_bytes(),TEXT)
        denied = True
        with self.assertRaises(Problem):
            q.preview_attachment(**ARGS)
        self.assertFalse(newer.exists())
        self.assertEqual(q.get_cache_status()["memoryBytes"],0)

    def test_clear_requires_confirmation(self):
        q = self.q
        tmp = Path(q.preview_attachment(**ARGS)["localPath"])
        saved = Path(q.download_attachment(**ARGS,confirm_save=True)["localPath"])
        for args in [{},{"confirm":False},{"confirm":"true"},{"confirm":1}]:
            self.assertIn("error",dispatch(q,"clear_preview_cache",args))
            self.assertTrue(tmp.exists())
        self.assertEqual(q.clear_preview_cache(True)["clearedBytes"],len(TEXT))
        self.assertFalse(tmp.exists())
        self.assertEqual(saved.read_bytes(),TEXT)

    def test_expiry_and_limits(self):
        f = self.q.files
        with patch("henubci_mcp.attachments.local_files.CACHE_LIMIT",4):
            f.remember("a",b"123")
            f.remember("b",b"456")
            self.assertIsNone(f.cached("a"))
            self.assertEqual(f.cached("b"),b"456")
            first = Path(f.write("first.txt",b"123",True)["localPath"])
            f.write("second.txt",b"456",True)
            self.assertFalse(first.exists())
        with patch("henubci_mcp.attachments.local_files.time.time",return_value=10**10+TTL):
            self.assertIsNone(f.cached("b"))
            f.cleanup()
            self.assertEqual(f.status()["previewCount"],0)

    def test_text_continuation(self):
        raw = ("甲"*12000+"乙").encode()
        first = read_document(raw,"txt",1,0,1,"off")
        self.assertFalse(first["complete"])
        end = read_document(raw,"txt",limit=1,ocr="off",**first["next"])
        self.assertIsNone(end["next"])
        self.assertEqual(end["sections"][0]["text"],"乙")

    def test_search_literal_and_cursor(self):
        raw = b".aB "*31
        first = read_document(raw,"md",1,0,1,"off",".AB")
        self.assertFalse(first["complete"])
        self.assertEqual(len(first["matches"]),30)
        last = read_document(raw,"md",limit=1,ocr="off",keyword=".AB",**first["next"])
        self.assertEqual([x["offset"] for x in last["matches"]],[120])
        self.assertFalse(read_document(raw,"md",1,0,1,"off","a.*")["matches"])

    def test_docx_and_invalid_input(self):
        raw = BytesIO()
        with ZipFile(raw,"w") as z:
            z.writestr("word/document.xml",'<w:document xmlns:w="urn:word"><w:body><w:p><w:r><w:t>中文</w:t></w:r></w:p></w:body></w:document>')
        out = read_document(raw.getvalue(),"docx",1,0,1,"off")
        self.assertEqual(out["sections"][0]["text"],"中文")
        for ext in ("doc","docx","pdf","zip"):
            with self.assertRaises(Problem):
                read_document(b"invalid",ext,1,0,1,"auto")

    def test_ocr_off(self):
        from examples.demo import PNG
        out = read_document(PNG,"png",1,0,1,"off")
        self.assertFalse(out["complete"])
        self.assertEqual(out["issues"][0]["method"],"no_text")

    def test_pdf_pages_and_missing_text(self):
        stream = b"BT /F1 18 Tf 20 50 Td (Test result) Tj ET"
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 /MediaBox [0 0 200 100] >>",
            b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 5 0 R >> >> /Contents 6 0 R >>",
            b"<< /Type /Page /Parent 2 0 R /Resources << >> >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        ]
        pdf = b"%PDF-1.4\n"
        offsets = []
        for i, obj in enumerate(objects,1):
            offsets.append(len(pdf))
            pdf += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
        start = len(pdf)
        pdf += b"xref\n0 7\n0000000000 65535 f \n"
        pdf += b"".join(b"%010d 00000 n \n" % i for i in offsets)
        pdf += b"trailer\n<< /Size 7 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % start
        data = read_document(pdf,"pdf",1,0,8,"off","result")
        self.assertEqual(data["matches"][0]["page"],1)
        self.assertEqual(data["issues"][0]["page"],2)
        self.assertFalse(data["complete"])
