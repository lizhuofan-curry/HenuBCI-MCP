"""Synthetic account, attachment and file lifecycle tests."""
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import httpx
from examples.demo import FILE, RESULT, PNG, TEXT, respond
from henubci_mcp.attachments.local_files import MAX_BYTES, TTL
from service import Queries, dispatch

ARGS = {"task_id":7, "file_id":FILE}
ORIGIN = "https://fixture.invalid"


class AttachmentTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def query(self, handler=respond, member=1, origin=ORIGIN):
        client = self.enterContext(httpx.Client(base_url=origin, transport=httpx.MockTransport(handler)))
        return Queries(client, member, "模拟用户", self.root)

    def test_status_and_identity(self):
        q = self.query()
        self.assertEqual(q.get_current_user(), {"memberId":1, "name":"模拟用户"})
        self.assertTrue(q.get_connection_status()["connected"])
        for code, state in [(401,"expired"), (403,"forbidden"), (503,"unavailable")]:
            q = self.query(lambda req: httpx.Response(code, text="PRIVATE"))
            self.assertEqual(q.get_connection_status()["state"], state)
            out = dispatch(q, "get_current_user", {})
            self.assertIn("error", out)
            self.assertNotIn("PRIVATE", str(out))
        def offline(req):
            raise httpx.ConnectError("PRIVATE")
        self.assertEqual(self.query(offline).get_connection_status()["state"], "offline")

    def test_replay_history(self):
        q = self.query()
        first = q.list_task_attachments(7)
        task, result = first["attachments"]
        self.assertEqual(task["arguments"], ARGS)
        self.assertEqual((result["source"], result["roundNumber"], result["version"]), ("submission",1,4))
        self.assertEqual(Path(q.preview_attachment(**result["arguments"])["localPath"]).read_bytes(), PNG)
        self.assertEqual(q.list_task_attachments(7,before=first["nextBefore"])["attachments"], [])
        old = q.list_task_attachments(7,round_id=6)
        self.assertEqual(old["attachments"][0]["arguments"]["round_id"],6)
        self.assertNotIn("PRIVATE",str(old))

    def test_late_history_page(self):
        def handler(req):
            if not req.url.path.endswith("/snapshot"):
                return respond(req)
            body = respond(req).json()
            body["data"]["submissions"][0]["attachments"] = [dict(id=RESULT,name="结果.png",size=len(PNG))]
            return httpx.Response(200,json=body)
        q = self.query(handler)
        args = q.list_task_attachments(7,round_id=6,before=2)["attachments"][0]["arguments"]
        self.assertEqual(args,dict(task_id=7,round_id=6,before=2,file_id=RESULT))
        self.assertEqual(q.preview_attachment(**args)["sha256"],sha256(PNG).hexdigest())

    def test_private_and_persistent(self):
        q = self.query()
        tmp = Path(q.preview_attachment(**ARGS)["localPath"])
        paths = [Path(q.download_attachment(**ARGS,confirm_save=True)["localPath"]) for _ in range(2)]
        self.assertNotEqual(*paths)
        for path in [tmp,*paths]:
            self.assertEqual(path.read_bytes(),TEXT)
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
            self.assertEqual(path.parent.stat().st_mode & 0o777,0o700)
        q.files.cleanup(logout=True)
        self.assertFalse(tmp.exists())
        self.assertTrue(all(p.exists() for p in paths))

    def test_ttl_and_isolation(self):
        q = self.query()
        a,b,c = [Path(x.preview_attachment(**ARGS)["localPath"]) for x in
                 (q,self.query(member=2),self.query(origin="https://other.invalid"))]
        self.assertEqual(len({p.parent for p in (a,b,c)}),3)
        now = a.stat().st_mtime
        with patch("henubci_mcp.attachments.local_files.time.time",return_value=now+TTL+1):
            q.files.cleanup()
        self.assertFalse(a.exists())
        self.assertTrue(b.exists() and c.exists())

    def test_expiry_clears_preview(self):
        for code in (401,403):
            def expired(req):
                if req.url.path.endswith("/snapshot"):
                    return respond(req)
                return httpx.Response(code,text="PRIVATE")
            q = self.query()
            tmp = Path(q.preview_attachment(**ARGS)["localPath"])
            saved = Path(q.download_attachment(**ARGS,confirm_save=True)["localPath"])
            out = dispatch(self.query(expired),"preview_attachment",ARGS)
            self.assertIn("error",out)
            self.assertFalse(tmp.exists())
            self.assertTrue(saved.exists())

    def test_no_unconfirmed_or_unreferenced_download(self):
        def capture(req):
            self.assertTrue(req.url.path.endswith("/snapshot"))
            return respond(req)
        q = self.query(capture)
        for args in [ARGS,dict(ARGS,confirm_save=False),dict(ARGS,confirm_save=True,path="/tmp/other"),
                     dict(task_id=7,file_id=RESULT,round_id=8,confirm_save=True)]:
            self.assertIn("error",dispatch(q,"download_attachment",args))
        self.assertEqual(list(self.root.iterdir()),[])

    def test_original_pdf_and_malformed_responses(self):
        pdf = b"%PDF-1.4\n%%EOF\n"
        def handler(req):
            if req.url.path.endswith("/snapshot"):
                body = respond(req).json()
                body["data"]["round"]["attachments"][0].update(name="../资料/题目.PDF",size=size)
                return httpx.Response(200,json=body)
            self.assertFalse(req.url.query)
            return httpx.Response(status,content=data,headers={"Content-Type":mime})
        q = self.query(handler)
        size,status,mime,data = len(pdf),200,"application/octet-stream",pdf
        item = q.preview_attachment(**ARGS)
        path = Path(item["localPath"])
        self.assertTrue(path.is_relative_to(self.root))
        self.assertEqual(path.suffix,".pdf")
        self.assertEqual(path.read_bytes(),pdf)
        for size,status,mime,data in [(len(pdf),200,"text/html",pdf),(len(pdf),302,mime,pdf),
                (len(pdf),200,mime,b"X"*len(pdf)),(1,200,mime,pdf),(len(pdf)+1,200,mime,pdf),
                (MAX_BYTES+1,200,mime,pdf)]:
            # Exercise a new transfer, not a previously validated cache hit.
            self.assertIn("error",dispatch(self.query(handler),"preview_attachment",ARGS))
        self.assertEqual(list(path.parent.iterdir()),[path])

    def test_directory_symlink_rejected(self):
        outside = self.root/"outside"
        outside.mkdir(mode=0o700)
        os.symlink(outside,self.root/"previews")
        self.assertIn("error",dispatch(self.query(),"preview_attachment",ARGS))
        self.assertEqual(list(outside.iterdir()),[])
