"""Local-only checks. No real identities, desktop automation or remote site."""
import asyncio
import io
import importlib.util
import json
import stat
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from henubci import parse
from henubci_mcp.tasks import interactive as forms, approval


class CompareTests(unittest.TestCase):
    def test_opt_in(self):
        self.assertTrue(parse(["pair", "--match"])[1]["match"])
        self.assertFalse(parse(["pair", "--inline"])[1]["match"])
        for flag in ("--inline", "--quick"):
            with patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
                parse(["pair", "--match", flag])

    def test_code_preserves_all_digits(self):
        self.assertEqual(approval.grouped_code("000112abaaaa"), "0001 12ab aaaa")
        for code in (None, "ABCD12345678", "000112abaaaa\n", "000112ab", "000112abaaa!"):
            with self.assertRaises(ValueError):
                approval.grouped_code(code)

    def simulate(self, data, local, expires=False):
        conn = Mock()
        actor = Mock(origin="https://example.invalid", member=1)
        actor.preview.return_value = (dict(action="complete"), Mock())
        clock = [0]
        def check(origin, member, code, end, connection):
            self.assertEqual((origin, member, connection), (actor.origin, 1, conn))
            self.assertEqual(len(code), 14)
            if expires:
                clock[0] = end
            return local
        with patch.dict("sys.modules", {"henubci_mcp.ui.pair_match": NS(compare=check)}), \
             patch.object(approval, "monotonic", side_effect=lambda: clock[0]), \
             patch("builtins.print"), patch("builtins.input", side_effect=AssertionError):
            approval.run_channel(actor, conn, io.BytesIO(data), match=True, inline=True)
        return actor, [json.loads(row.args[0]) for row in conn.sendall.call_args_list]

    def test_both_required(self):
        for data, local, expires in ((b"", True, False), (b"paired\n", False, False),
                                     (b"paired\n", True, True), (b"yes\n", True, False)):
            with self.assertRaises(approval.Problem):
                self.simulate(data, local, expires)

    def test_no_upload_sync_cleanup_or_other_drafts(self):
        key = str(uuid4())
        actor, rows = self.simulate(f"paired\nupload\nsync\ncleanup:{key}\n{key}\n".encode(), True)
        self.assertTrue(rows[0]["match"])
        self.assertEqual(rows[1:], [{"paired": True}] + [{"unsupported": True}] * 4)
        actor.sync.assert_not_called()
        actor.cleanup.assert_not_called()
        actor.upload.assert_not_called()
        actor.preview.assert_called_once_with(key)
        actor.preview.return_value[1].assert_not_called()


class ReuseTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_live_owner_reuses_no_extension(self):
        tools = {}
        def register(**kwargs):
            return lambda fn: tools.setdefault(fn.__name__, fn)
        forms.register_interactive(NS(tool=register), Mock())
        ctx = NS(session=NS(client_params=NS(capabilities=NS(elicitation=NS(form={})))),
                 elicit=AsyncMock(return_value=NS(action="accept", data=NS(trusted=True))))
        reader = asyncio.StreamReader()
        for packet in [dict(compare="000112abaaaa", match=True, inline=True, memberId=1,
                            origin="https://example.invalid"), dict(paired=True), dict(unsupported=True)]:
            reader.feed_data(json.dumps(packet).encode()+b"\n")
        writer = Mock(drain=AsyncMock(), is_closing=Mock(return_value=False))
        info = NS(st_uid=forms.os.getuid(), st_mode=stat.S_IFSOCK | 0o600)
        async def pair(c):
            return (await tools["pair_confirmation_client"](ctx=c))["result"]
        with patch.object(forms.os,"lstat",return_value=info), patch.object(
            forms.asyncio, "open_unix_connection", return_value=(reader,writer)
        ) as connect, patch.object(forms, "time") as clock:
            clock.monotonic.return_value = 1
            result = await pair(ctx)
            self.assertTrue(result["inlineOnly"])
            self.assertNotIn("12ab", str(result))
            self.assertIn("0001 12ab aaaa", ctx.elicit.await_args.args[0])
            clock.monotonic.return_value = 60
            self.assertEqual((await pair(NS(session=NS(client_params=ctx.session.client_params))))["reason"],
                             "other_session")
            self.assertEqual((await pair(ctx))["validSeconds"], 841)
            reply = await tools["request_task_confirmation"](operation_id=str(uuid4()), ctx=ctx)
            self.assertEqual(reply["result"]["reason"], "outside_pair_scope")
            self.assertTrue((await pair(ctx))["reused"])
            writer.close.assert_not_called()
            connect.assert_awaited_once()
            ctx.elicit.assert_awaited_once()
            clock.monotonic.return_value = 901
            with patch.object(forms.os, "lstat", side_effect=FileNotFoundError):
                self.assertFalse((await pair(ctx))["paired"])
            writer.close.assert_called_once()


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "optional desktop")
class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])
        if cls.app.platformName() != "offscreen":
            raise unittest.SkipTest("require offscreen Qt")
        cls.app.setQuitOnLastWindowClosed(False)

    def test_dismiss_deadline_disconnect(self):
        import socket
        from time import monotonic
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QDialogButtonBox, QCheckBox
        from henubci_mcp.ui.pair_match import compare

        for case in ("cancel", "expired", "closed", "match"):
            observed = []
            def act():
                window = self.app.activeModalWidget()
                if not window:
                    return
                buttons = window.findChild(QDialogButtonBox)
                yes = buttons.button(QDialogButtonBox.Ok)
                observed.append((yes.isEnabled(), buttons.button(QDialogButtonBox.Cancel).isDefault()))
                if case == "match":
                    window.findChild(QCheckBox).click()
                    yes.click()
                else:
                    window.reject()

            left, right = socket.socketpair()
            with left, right:
                deadline = monotonic() + (0 if case == "expired" else 2)
                if case == "closed":
                    right.close()
                if case in ("match", "cancel"):
                    QTimer.singleShot(30, act)
                result = compare("https://example.invalid", 1, "0000 1234 abcd", deadline, left)
                self.assertEqual(result, case == "match")
                if case in ("match", "cancel"):
                    self.assertEqual(observed, [(False, True)])
