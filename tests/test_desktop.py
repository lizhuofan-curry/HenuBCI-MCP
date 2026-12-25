"""Qt integration smoke tests, skipped without the optional desktop extra."""

import os
from pathlib import Path
import tempfile
import time
from contextlib import chdir
import unittest
from unittest.mock import patch
import importlib.util
import httpx


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "optional desktop dependencies")
class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(patch.dict(os.environ, HENUBCI_ORIGIN=""))

    def wait(self, w):
        until = time.monotonic() + 12
        while w.busy and time.monotonic() < until:
            self.app.processEvents()
            time.sleep(0.012)
        self.app.processEvents()
        self.assertFalse(w.busy)
        self.assertFalse(w.banner.isVisible(), w.banner.text())

    def create(self, demo):
        from henubci_mcp.ui.desktop import Center

        w = Center(demo, tray=False)
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.shutdown)
        self.addCleanup(w.hide)
        w.show()
        self.wait(w)
        return w

    def test_search_and_highlight(self):
        from PySide6.QtWidgets import QPushButton, QPlainTextEdit

        w = self.create(True)
        self.assertTrue(w.connected)
        self.assertFalse(w.monitor.isActive())
        w.search()
        w.run_search()
        self.wait(w)
        hits = [b for b in w.findChildren(QPushButton) if b.text() == "定位原文"]
        self.assertEqual(len(hits), 2)
        hits[0].click()
        self.wait(w)
        view = w.findChild(QPlainTextEdit)
        cursor = view.document().find("实验")
        self.assertFalse(cursor.isNull())
        self.assertEqual(cursor.charFormat().background().color().name(), "#ffe18a")
        view.window().accept()
        w.watches()
        self.wait(w)
        self.assertEqual(w.current, "watch")

    def test_gui_login_and_logout(self):
        from PySide6.QtWidgets import QPushButton, QLineEdit, QCheckBox, QMessageBox
        from examples import demo

        w = self.create(False)
        self.assertFalse(w.connected)
        fields = w.findChildren(QLineEdit)
        for field, value in zip(fields, ["https://fixture.invalid", "test", "mock"]):
            field.setText(value)
        consent = w.findChild(QCheckBox)
        submit = next(b for b in w.findChildren(QPushButton) if b.text() == "登录并启动本机服务")
        submit.click()
        self.assertFalse(w.busy)
        self.assertFalse(Path(".personal.sock").exists())
        consent.setChecked(True)
        q = demo.fixture()
        self.addCleanup(q.client.close)
        client = httpx.Client(
            base_url="https://fixture.invalid",
            transport=httpx.MockTransport(lambda req: httpx.Response(200)),
        )
        client.cookies.set("mock", "MOCK")
        with (
            patch("henubci_mcp.ui.desktop_session.httpx.Client", return_value=client),
            patch("henubci_mcp.ui.desktop_session.login", return_value=q),
        ):
            submit.click()
            self.assertEqual(fields[2].text(), "")
            self.wait(w)
            self.assertTrue(w.connected)
            self.assertTrue(q.task_proposals)
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                w.account_action()
            self.wait(w)
            self.assertFalse(w.connected)
            self.assertFalse(Path(".personal.sock").exists())

    def test_planning_tools(self):
        from PySide6.QtWidgets import QComboBox, QPushButton, QPlainTextEdit
        w = self.create(True)
        w.nav["planning"].click()
        self.assertFalse(w.nav["planning"].icon().isNull())
        selector = w.findChild(QComboBox)
        self.assertEqual(selector.count(),7)
        submit = next(b for b in w.findChildren(QPushButton) if b.text()=="查询")
        output = w.findChild(QPlainTextEdit)
        for i, phrase in enumerate(["示例课程","未设截止日期","工作日优先","任务","修订 2","模拟工作","周报草稿"]):
            selector.setCurrentIndex(i)
            submit.click()
            self.wait(w)
            self.assertIn(phrase,output.toPlainText())
