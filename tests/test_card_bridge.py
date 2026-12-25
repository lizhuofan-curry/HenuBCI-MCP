"""Local, simulated card channels only. No accounts or external hosts."""
import asyncio
from contextlib import closing
import importlib.util
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from henubci_mcp.tasks.card_bridge import CARDS, Source, card_server, directory, offer, validate
from henubci_mcp.tasks.approval import Approver
from henubci_mcp.attachments.local_files import Problem


class Cards(IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch("pathlib.Path.home", return_value=Path(tmp.name)))
        self.folder = directory("qa")
        self.origin = "https://fixture.invalid"
        self.key = str(uuid4())

    async def test_tools_are_local_and_take_no_business_decision(self):
        server = card_server("qa")
        tools = {t.name: t for t in await server.list_tools()}
        self.assertEqual(set(tools), set(CARDS))
        for name, tool in tools.items():
            self.assertEqual(set(tool.inputSchema["properties"]),
                             {"operation_id"} if name == "request_task_confirmation" else set())
        self.assertTrue(tools["request_task_confirmation"].annotations.destructiveHint)
        for name in CARDS:
            with self.assertRaises(ValueError):
                await server.call_tool(name, {"operation_id":self.key, "choice":"accept"})

    def test_reject_handoff_from_other_account_or_site(self):
        for member, origin in [(2,self.origin),(1,"https://other.invalid")]:
            client = Mock(base_url=self.origin)
            call = Mock(return_value={"data":{"approvalOrigin":origin,"memberId":member}})
            with self.assertRaises(Problem):
                Approver(client, 1, call).preview(self.key)
            client.post.assert_not_called()

    def test_reject_unsafe_channel(self):
        for name in ("", "/tmp", "../tmp", "bad/name", "a"*25, "x\n"):
            with self.assertRaises(ValueError):
                directory(name)
        self.folder.chmod(0o755)
        with self.assertRaises(ValueError):
            directory("qa")
        (self.folder.parent/"alias").symlink_to(self.folder)
        with self.assertRaises(ValueError):
            directory("alias")

    def test_only_reads(self):
        for name, args in [("get_my_permissions",{"x":1}), ("get_operation_status",{}),
                           ("get_operation_preview",{"operation_id":"wrong"}),
                           ("get_operation_status",{"operation_id":self.key,"answer":"accept"}),
                           ("prepare_create_task",{}), ("request_task_confirmation",{})]:
            with self.assertRaises(ValueError):
                validate(name,args)

    async def test_channel_collision_stops_before_oauth(self):
        from henubci_mcp import portable
        from henubci_mcp.tasks.card_bridge import reserve
        path = self.folder / "source.sock"
        with reserve(self.folder), patch.object(portable, "authorized") as oauth:
            before = path.lstat()
            with self.assertRaises(OSError):
                await portable.run(self.origin + "/connect/mcp", "qa")
            oauth.assert_not_called()
            self.assertTrue(os.path.samestat(before, path.lstat()))
        self.assertFalse(path.exists())

    async def test_cancelled_oauth_releases_only_own_socket(self):
        from henubci_mcp import portable
        path = self.folder / "source.sock"
        def cancel(url):
            self.assertTrue(path.is_socket())
            with self.assertRaises(OSError):
                Source(self.folder)
            raise asyncio.CancelledError()
        with patch.object(portable, "authorized", side_effect=cancel):
            with self.assertRaises(asyncio.CancelledError):
                await portable.run(self.origin + "/connect/mcp", "qa")
        self.assertFalse(path.exists())
        from henubci_mcp.tasks.card_bridge import reserve
        with reserve(self.folder):
            path.unlink()
            path.write_text("replacement")
        self.assertEqual(path.read_text(), "replacement")

    @skipUnless(os.name == "posix", "Unix card channels")
    async def test_host_termination_releases_channel(self):
        import sys
        script = """
import asyncio
from henubci_mcp import portable
async def wait_for_stop(*args):
    print('bound', flush=True)
    await asyncio.Event().wait()
portable._connect = wait_for_stop
asyncio.run(portable._remote_cli('https://fixture.invalid/connect/mcp', 'qa'))
"""
        child = await asyncio.create_subprocess_exec(
            sys.executable, "-B", "-c", script, stdout=asyncio.subprocess.PIPE,
            cwd=Path(__file__).resolve().parents[1], env={**os.environ, "HOME": str(Path.home())})
        try:
            self.assertEqual(await asyncio.wait_for(child.stdout.readline(), 10), b"bound\n")
            path = self.folder / "source.sock"
            self.assertTrue(path.is_socket())
            child.terminate()
            self.assertEqual(await asyncio.wait_for(child.wait(), 5), 0)
            self.assertFalse(path.exists())
            from henubci_mcp.tasks.card_bridge import reserve
            with reserve(self.folder):
                self.assertTrue(path.is_socket())
        finally:
            if child.returncode is None:
                child.kill()
                await child.wait()

    async def test_pinned_and_exclusive(self):
        data = {"approvalOrigin": self.origin, "memberId":1, "canPrepare":True}
        remote = NS(call_tool=AsyncMock(return_value=NS(isError=False,structuredContent=data)))
        async with offer(self.folder, remote, self.origin):
            with self.assertRaises(OSError):
                async with offer(self.folder, remote, self.origin):
                    self.fail()
            with closing(Source(self.folder)) as call:
                result = await asyncio.to_thread(call, "get_my_permissions", {})
                self.assertEqual(result, {"data":data})
                with closing(Source(self.folder)) as another:
                    with self.assertRaises((OSError,ValueError)):
                        await asyncio.to_thread(another, "get_my_permissions", {})
                data["canPrepare"] = False
                with self.assertRaises(ValueError):
                    await asyncio.to_thread(call, "get_my_permissions", {})
        self.assertFalse((self.folder/"source.sock").exists())

    async def test_mismatched_id_and_no_ticket(self):
        for data in ({"operationId":str(uuid4())}, {"operationId":self.key,"ticket":"private"}):
            remote = NS(call_tool=AsyncMock(return_value=NS(isError=False, structuredContent=data)))
            async with offer(self.folder, remote, self.origin):
                with closing(Source(self.folder)) as call:
                    with self.assertRaises(ValueError):
                        await asyncio.to_thread(call, "get_operation_preview", {"operation_id":self.key})

    @skipUnless(importlib.util.find_spec("PySide6"), "optional desktop")
    def test_waiting_dialog_connects_without_tty(self):
        import socket
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import QTimer
        from henubci_mcp.ui.card_pair import waiting
        app = QApplication.instance() or QApplication([])
        app.setQuitOnLastWindowClosed(False)
        with socket.socket(socket.AF_UNIX) as sock, socket.socket(socket.AF_UNIX) as client:
            endpoint = str(self.folder/"dialog.sock")
            sock.bind(endpoint)
            sock.listen(1)
            QTimer.singleShot(5,lambda:client.connect(endpoint))
            timeout = QTimer()
            timeout.setSingleShot(True)
            timeout.timeout.connect(lambda: app.activeModalWidget() and app.activeModalWidget().reject())
            timeout.start(2500)
            try:
                waiting(sock)
            finally:
                timeout.stop()
            self.assertEqual(sock.gettimeout(), 1)
