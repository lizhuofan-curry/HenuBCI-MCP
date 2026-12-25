"""HenuBCI desktop and system tray. Qt is optional for the stdio server."""

import os
from pathlib import Path
import sys
import re
from datetime import datetime
import signal
from PySide6.QtCore import Qt, QObject, QThread, Signal, Slot, QSize, QTimer, QLockFile
from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor, QPen, QTextCursor, QTextCharFormat
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QFrame,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QMenu,
    QSystemTrayIcon,
    QMessageBox,
    QDialog,
    QComboBox,
    QCheckBox,
    QPlainTextEdit,
    QSizePolicy,
)
from henubci_mcp.ui.desktop_session import DesktopSession
from henubci_mcp.tasks.watchlist import report_rows, names
from service import Problem, VERSION, TOOLS
from connect import trusted_origin

STYLE = """
QWidget { color:#17293a; font-size:14px; }
QWidget#base,QWidget#body,QScrollArea {background:#f5f7fa; border:0}
QFrame#rail { background:#102839; }
QFrame#card {background:white; border:1px solid #dfe6ec; border-radius:14px;}
QFrame#band {background:#e1f3ee;border-radius:13px;}
QFrame#bar {background:#fff; border-bottom:1px solid #e0e6ec;}
QLabel { background:transparent; border:none; }
QLabel#muted { color:#627586; font-size:13px; }
QLabel#caps {color:#8da7ba; font-size:12px; font-weight:600;}
QLabel#title { font-size:27px;font-weight:700; }
QLabel#heading {font-size:17px;font-weight:600;}
QLabel#brand {color:#fff; font-size:21px; font-weight:700;}
QLabel#chip {background:#dcf4eb; color:#09634e; border-radius:10px;padding:5px 10px;font-weight:600;font-size:12px;}
QLabel#alert {background:#fff1db;color:#874409;border-radius:8px;padding:9px 12px;}
QPushButton {background:#ffffff; border:1px solid #dae2e9; border-radius:9px;
    font-weight:500;padding:8px 14px;color:#244054;}
QPushButton:hover {background:#ebf5f4;border-color:#72b3a8;}
QPushButton:pressed {background:#dcefe9;}
QPushButton#primary {background:#087d70;color:white;border:none;font-weight:600;padding:9px 18px;}
QPushButton#primary:hover {background:#076259;}
QPushButton#link {background:transparent;border:0;color:#087565;padding:6px;font-weight:600;}
QPushButton#link:hover {background:#e3f4ef;}
QPushButton#nav {background:transparent;color:#c2d4df;text-align:left;padding:12px 15px;border:0;}
QPushButton#nav:checked {background:#215161;color:#e6fdfa;font-weight:600;}
QPushButton#nav:hover {background:#1b4051;}
QPushButton:disabled {color:#8194a4;}
QComboBox,QLineEdit,QPlainTextEdit {background:white;border:1px solid #d6dfe6;border-radius:9px;padding:9px;color:#173042;selection-background-color:#097b70;selection-color:white;}
QLineEdit:focus {border-color:#087d70;}
QDialog,QMessageBox {background:#f5f7fa;}
QMenu {background:white;color:#173042;}
QMenu::item:selected {background:#d4eee7;}
QScrollBar:vertical {background:transparent;width:8px}
QScrollBar::handle:vertical {background:#c4d1db;border-radius:4px;min-height:28px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}
"""


def glyph(name, color="#c0dae4"):
    pm = QPixmap(72, 72)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(3, 3)
    p.setPen(QPen(QColor(color), 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))

    def lines(*points):
        for a, b in zip(points, points[1:]):
            p.drawLine(*a, *b)

    if name == "home":
        for x in (3, 14):
            for y in (3, 14):
                p.drawRoundedRect(x, y, 7, 7, 1.5, 1.5)
    elif name == "tasks":
        p.drawRoundedRect(4, 4, 16, 18, 3, 3)
        lines((8, 12), (11, 15), (16, 10))
        p.drawLine(9, 2, 15, 2)
    elif name == "watch":
        lines((2, 13), (6, 13), (10, 4), (14, 20), (17, 11), (22, 11))
    elif name == "search":
        p.drawEllipse(3, 3, 14, 14)
        p.drawLine(15, 15, 21, 21)
    elif name == "messages":
        p.drawRoundedRect(2, 5, 20, 14, 3, 3)
        lines((3, 7), (12, 13), (21, 7))
    elif name in ("planning", "week"):
        p.drawRoundedRect(3, 5, 18, 16, 3, 3)
        for x in (8, 16):
            p.drawLine(x, 2, x, 7)
        p.drawLine(3, 10, 21, 10)
        lines((8, 15), (11, 18), (16, 13))
    elif name == "people":
        for x in (3, 13):
            p.drawEllipse(x + 1, 4, 6, 6)
            p.drawArc(x - 1, 13, 10, 12, 0, 180 * 16)
    elif name == "report":
        p.drawRoundedRect(4, 2, 16, 20, 2, 2)
        for y in (7, 12, 17):
            p.drawLine(8, y, 16 if y < 17 else 12, y)
    elif name == "refresh":
        p.drawArc(4, 4, 16, 16, 46 * 16, 286 * 16)
        lines((14, 8), (20, 8), (20, 2))
    elif name == "settings":
        for y, x in ((5, 8), (12, 16), (19, 10)):
            p.drawLine(3, y, x - 2, y)
            p.drawLine(x + 2, y, 21, y)
            p.drawEllipse(x - 2, y - 2, 4, 4)
    else:
        p.drawArc(4, 4, 16, 16, 120 * 16, 300 * 16)
        p.drawLine(12, 2, 12, 11)
    p.end()
    return QIcon(pm)


def mark(color="#50dac4", mask=False):
    pm = QPixmap(72, 72)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), 6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    for i, h in enumerate([8, 28, 50, 24, 38, 14]):
        x = 7 + i * 11
        p.drawLine(x, 36 - h // 2, x, 36 + h // 2)
    p.end()
    icon = QIcon(pm)
    icon.setIsMask(mask)
    return icon


def label(text, style="", wrap=False):
    q = QLabel(str(text))
    q.setTextFormat(Qt.PlainText)
    q.setObjectName(style)
    q.setWordWrap(wrap)
    if wrap:
        q.setTextInteractionFlags(Qt.TextSelectableByMouse)
        q.setMinimumWidth(0)
        q.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return q


def btn(text, fn, style=""):
    b = QPushButton(text)
    icon = {"刷新": "refresh", "详情": "report", "检索": "search", "查询": "search",
            "查看原文": "report", "检索附件": "search", "定位原文": "search",
            "查看消息": "messages", "查找任务": "tasks", "关注此任务": "watch"}.get(text)
    if icon:
        b.setIcon(glyph(icon, "#ffffff" if style == "primary" else "#087b6a"))
    b.setObjectName(style)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(lambda checked=False: fn())
    return b


def layout(parent=None, h=False, pad=0, gap=10):
    box = (QHBoxLayout if h else QVBoxLayout)(parent)
    box.setContentsMargins(pad, pad, pad, pad)
    box.setSpacing(gap)
    return box


def row(box):
    line = layout(h=True)
    box.addLayout(line)
    return line


def panel(box, kind="card", pad=18, stretch=0):
    w = QFrame()
    w.setObjectName(kind)
    box.addWidget(w, stretch)
    return layout(w, pad=pad)


def entry(placeholder):
    w = QLineEdit()
    w.setPlaceholderText(placeholder)
    w.setClearButtonEnabled(True)
    w.setMinimumWidth(80)
    return w


def short_date(value):
    return str(value or "")[:16].replace("T", " ")


class Worker(QObject):
    done = Signal(object, str)

    def __init__(self, session):
        super().__init__()
        self.session = session

    @Slot(str, object)
    def run(self, op, args):
        try:
            result = self.session.run(op, args)
        except Problem as err:
            self.done.emit(None, str(err))
        except Exception:
            self.done.emit(None, "请求未完成，请检查连接与本机权限后重试。")
        else:
            self.done.emit(result, "")


class Center(QMainWindow):
    request = Signal(str, object)

    def __init__(self, demo=False, session=None, tray=True):
        super().__init__()
        self.session = session or DesktopSession(demo)
        self.demo = self.session.demo
        self.setWindowTitle("HenuBCI MCP   ·   " + ("离线演示" if self.demo else "控制中心"))
        self.resize(1060, 735)
        self.setMinimumSize(855, 620)
        self.setWindowIcon(mark("#0f887a"))
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.connected = False
        self.busy = False
        self.quitting = False
        self.monitor = QTimer(self)
        self.monitor.setInterval(15 * 60 * 1000)
        self.monitor.timeout.connect(self.tick)
        self.notified = None
        self.watch_offset = 0
        self.current = "home"
        self.refresh = self.home
        self.thread = QThread(self)
        self.worker = Worker(self.session)
        self.worker.moveToThread(self.thread)
        self.thread.finished.connect(self.worker.deleteLater)
        self.request.connect(self.worker.run)
        self.worker.done.connect(self.finish)
        self.thread.start()
        base = QWidget()
        base.setObjectName("base")
        self.setCentralWidget(base)
        outer = layout(base, True, gap=0)
        sidebar = QFrame()
        sidebar.setObjectName("rail")
        sidebar.setFixedWidth(198)
        outer.addWidget(sidebar)
        rail = layout(sidebar, pad=16, gap=6)
        logo = row(rail)
        icon = label("")
        icon.setPixmap(mark().pixmap(QSize(32, 32)))
        logo.addWidget(icon)
        logo.addWidget(label("HenuBCI", "brand"), 1)
        rail.addWidget(label("   MCP   /   控制中心", "caps"))
        rail.addSpacing(27)
        rail.addWidget(label("    工作区", "caps"))
        self.nav = {}
        for key, text, action in [
            ("home", "今日简报", self.home),
            ("tasks", "我的任务", self.tasks),
            ("watch", "关注动态", self.watches),
            ("search", "附件检索", self.search),
            ("planning", "排期与周报", self.planning),
            ("messages", "消息中心", self.messages),
            ("settings", "连接与统计", self.settings),
        ]:
            if key == "settings":
                rail.addStretch()
                rail.addWidget(label("    系统", "caps"))
            b = btn(text, action, "nav")
            b.setIcon(glyph(key))
            b.setIconSize(QSize(19, 19))
            b.setCheckable(True)
            self.nav[key] = b
            rail.addWidget(b)
        self.exit_button = btn("退出控制中心", self.quit_app, "nav")
        self.exit_button.setIcon(glyph("exit"))
        self.exit_button.setIconSize(QSize(19, 19))
        rail.addWidget(self.exit_button)
        rail.addSpacing(4)
        rail.addWidget(label("    v" + VERSION, "caps"))
        main = layout(gap=0)
        outer.addLayout(main, 1)
        bar = QFrame()
        bar.setObjectName("bar")
        line = layout(bar, True, 14)
        self.breadcrumb = label("个人工作台", "muted")
        line.addWidget(self.breadcrumb)
        line.addStretch()
        self.mode = label("模拟数据  ·  离线" if self.demo else "未连接", "chip")
        line.addWidget(self.mode)
        self.reload = btn("刷新", lambda: self.refresh())
        line.addWidget(self.reload)
        self.account = btn("登录", self.account_action)
        if not self.demo:
            line.addWidget(btn("对话配对", self.open_card_pair))
            line.addWidget(self.account)
        main.addWidget(bar)
        self.banner = label("", "alert", True)
        main.addWidget(self.banner)
        self.banner.hide()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        main.addWidget(self.scroll, 1)
        self.tray = None
        if tray and QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(mark("#111111", True), self)
            self.tray.setToolTip(self.windowTitle())
            self.menu = QMenu(self)
            self.tray_status = self.menu.addAction(self.mode.text())
            self.tray_status.setEnabled(False)
            self.menu.addSeparator()
            self.menu.addAction("打开控制中心", self.reveal)
            for name, fn in [
                ("今日简报", self.home),
                ("关注动态", self.watches),
                ("附件检索", self.search),
                ("排期与周报", self.planning),
                ("连接与统计", self.settings),
            ]:
                self.menu.addAction(name, lambda checked=False, f=fn: self.reveal(f))
            self.menu.addSeparator()
            if not self.demo:
                self.tray_account = self.menu.addAction("登录", lambda: self.reveal(self.account_action))
            self.menu.addAction("退出控制中心", self.quit_app)
            icons = {"打开控制中心": "home", "今日简报": "week", "排期与周报": "planning",
                     "关注动态": "watch", "附件检索": "search", "连接与统计": "settings",
                     "登录": "people", "退出控制中心": "exit"}
            for action in self.menu.actions():
                if action.text() in icons:
                    icon = glyph(icons[action.text()], "#17293a")
                    icon.setIsMask(True)
                    action.setIcon(icon)
            self.tray.setContextMenu(self.menu)
            self.tray.activated.connect(self.activate)
            self.tray.show()
        self.home()

    def open_card_pair(self):
        from PySide6.QtCore import QProcess
        if not QProcess.startDetached(sys.executable, ["-B", "-m", "henubci_mcp.ui.card_pair"],
                                      str(Path(__file__).resolve().parents[2]))[0]:
            QMessageBox.warning(self, "HenuBCI", "独立配对进程未启动。")

    def tick(self):
        if QApplication.activeModalWidget():
            return
        if (
            self.busy
            or self.quitting
            or not self.session.stack
            or not self.tray
            or not self.monitor.isActive()
        ):
            return

        def done(d):
            self.watch_offset = d["nextOffset"] or 0
            changes = [
                (x["taskId"], x["since"], tuple(x["fields"])) for x in d["items"] if x.get("fields")
            ]
            for tid, stamp, fields in changes:
                if self.notified.get(tid) != (stamp, fields):
                    self.tray.showMessage("HenuBCI", "关注任务有变化，打开控制中心查看。")
                    break
            for tid, stamp, fields in changes:
                self.notified[tid] = (stamp, fields)
            for item in d["items"]:
                if not item.get("fields") and not item.get("issue"):
                    self.notified.pop(item["taskId"], None)

        self.send("check_watched_tasks", dict(offset=self.watch_offset), done)

    def monitor_change(self, on):
        if on and self.session.stack and self.tray:
            self.notified = {}
            self.watch_offset = 0
            self.monitor.start()
        else:
            self.monitor.stop()
            self.notified = None

    def activate(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.reveal()

    def reveal(self, fn=None):
        if QApplication.activeModalWidget():
            QApplication.activeModalWidget().raise_()
            return
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if callable(fn) and not self.busy:
            fn()
        elif not self.demo and self.connected and not self.busy:
            self.home()

    def closeEvent(self, event):
        if self.quitting:
            event.accept()
        elif self.tray and self.tray.isVisible() and QSystemTrayIcon.isSystemTrayAvailable():
            self.hide()
            event.ignore()
        else:
            event.ignore()
            self.quit_app()

    def quit_app(self):
        if self.quitting:
            return
        self.monitor.stop()
        self.quitting = True
        self.hide()
        if self.tray:
            self.tray.hide()
        if not self.busy:
            QApplication.quit()

    def shutdown(self):
        self.quitting = True
        if self.tray:
            self.tray.hide()
        self.monitor.stop()
        self.thread.quit()
        self.thread.wait()
        try:
            self.session.close()
        except Problem as e:
            print(str(e), file=sys.stderr)

    def send(self, op, args, callback):
        if self.busy or self.quitting:
            return
        self.busy = True
        for k, b in self.nav.items():
            b.setChecked(k == self.current)
        self.callback = callback
        self.operation = op
        self.banner.hide()
        self.reload.setText("读取中…")
        self.centralWidget().setEnabled(False)
        self.request.emit(op, args)

    @Slot(object, str)
    def finish(self, data, error):
        self.busy = False
        if self.quitting:
            QApplication.quit()
            return
        self.centralWidget().setEnabled(True)
        self.reload.setText("刷新")
        cb, self.callback = self.callback, None
        if error:
            if self.operation in ("home", "login", "logout") or any(
                word in error for word in ("过期", "无权", "未开启", "未响应")
            ):
                self.offline(error)
            else:
                self.notice(error)
        else:
            cb(data)

    def notice(self, msg):
        self.banner.setText(msg)
        self.banner.show()

    def page(self, key, title, subtitle, refresh):
        self.current = key
        self.refresh = refresh
        self.banner.hide()
        self.breadcrumb.setText("个人工作台    /    " + title)
        for k, b in self.nav.items():
            b.setChecked(k == key)
        body = QWidget()
        body.setObjectName("body")
        body.setStyleSheet("QWidget#body {background:#f5f7fa;}")
        self.scroll.setWidget(body)
        box = layout(body, pad=27, gap=16)
        box.setAlignment(Qt.AlignTop)
        heading = row(box)
        symbol = label("")
        symbol.setPixmap(glyph(key, "#087b6a").pixmap(23, 23))
        heading.addWidget(symbol)
        heading.addWidget(label(title, "title"), 1)
        box.addWidget(label(subtitle, "muted", True))
        self.scroll.verticalScrollBar().setValue(0)
        return box

    def set_state(self, on):
        self.connected = on
        if not on:
            self.monitor_change(False)
        self.account.setText("退出登录" if self.session.stack else ("会话详情" if on else "登录"))
        if not self.demo:
            self.mode.setText(
                ("●  已连接" if on else "未连接") + ("  ·  本窗口" if self.session.stack else "")
            )
            if self.tray:
                self.tray_status.setText(self.mode.text())
                self.tray_account.setText(self.account.text())
        for k in ("tasks", "search", "watch", "messages", "planning"):
            self.nav[k].setEnabled(on)

    def account_action(self):
        if self.busy:
            return
        if QApplication.activeModalWidget():
            return
        if self.session.stack:
            if (
                QMessageBox.question(
                    self, "退出登录", "结束本窗口的会话并清理临时预览？本机关注记录将保留。"
                )
                == QMessageBox.Yes
            ):
                self.send("logout", {}, self.home_data)
        elif self.connected:
            self.settings()
        else:
            self.offline("")

    def offline(self, message):
        self.set_state(False)
        box = self.page(
            "home",
            "连接个人账号",
            "仅在可信设备使用。登录后 AI 可查询并向网站提交任务、工作记录、消息和课程等草稿。默认由本人独立确认。",
            self.home,
        )
        if message:
            self.notice(message)
        form = panel(box, pad=24)
        if self.session.stack:
            form.addWidget(
                label("当前会话由本窗口持有。请刷新重试，或退出登录后重新验证身份。", "", True)
            )
            form.addWidget(btn("退出登录", self.account_action))
            return
        form.addWidget(label("本人登录", "heading"))
        address = entry("可信网站地址，例如 https://lab.example.org")
        address.setText(os.environ.get("HENUBCI_ORIGIN", ""))
        user = entry("本人学号")
        password = entry("密码")
        password.setEchoMode(QLineEdit.Password)
        password.setClearButtonEnabled(False)
        for field in [address, user, password]:
            form.addWidget(field)
        consent = QCheckBox("已核对网站，允许所选 AI 客户端和模型获取查询结果并提交草稿")
        form.addWidget(consent)
        chat = QCheckBox("可选 · 授权对话执行 15 分钟")
        form.addWidget(chat)
        form.addWidget(label("授权后，本机 chat 客户端可直接发布或拒绝该连接新建的任务和公告，可能通知成员。网站无法验证回复是否本人输入。未获网站授权时保留独立确认。", "muted"))
        address.textChanged.connect(lambda: chat.setChecked(False))
        user.textChanged.connect(lambda: chat.setChecked(False))

        def submit():
            if not consent.isChecked():
                return self.notice("请核对网站地址并确认授权。")
            try:
                origin = trusted_origin(address.text())
            except Problem as err:
                return self.notice(str(err))
            secret = password.text()
            password.clear()
            self.send("login", dict(origin=origin, user=user.text(), password=secret, chat=chat.isChecked()), self.home_data)

        address.textChanged.connect(lambda: consent.setChecked(False))
        password.returnPressed.connect(submit)
        form.addWidget(btn("登录并启动本机服务", submit, "primary"))
        form.addWidget(label("密码不写入配置。切换账号前请先退出当前登录。", "muted"))
        box.addStretch()

    def home(self):
        self.send("home", {}, self.home_data)

    def home_batch(self, offset):
        self.send(
            "get_personal_briefing",
            dict(offset=offset),
            lambda data: self.home_data(dict(state="connected", data=data)),
        )

    def home_data(self, d):
        if d["state"] != "connected":
            return self.offline(d.get("message", ""))
        self.set_state(True)
        info = d["data"]
        day = datetime.fromisoformat(info["day"])
        box = self.page(
            "home",
            "今日简报",
            f"{day.year} 年 {day.month} 月 {day.day} 日    星期{'一二三四五六日'[day.weekday()]}    ·    北京时间",
            self.home,
        )
        due = info["deadlines"]
        unread = sum(m.get("unread", 0) for m in info["unreadByTask"]["messages"])
        grid = row(box)
        for text, n, col, fn in [
            ("待交任务", due["totalTodo"], "#087b6a", self.tasks),
            (
                "24 小时内",
                str(len(due["within24h"])) + ("+" if due["nextOffset"] else ""),
                "#b46d15",
                lambda: self.tasks("due"),
            ),
            ("待验收", info["reviews"]["total"], "#6857ad", lambda: self.tasks("review")),
            (
                "未读消息",
                str(unread) + ("+" if info["unreadByTask"]["nextBefore"] else ""),
                "#3368ad",
                self.messages,
            ),
        ]:
            c = panel(grid, pad=15, stretch=1)
            a = row(c)
            a.addWidget(label(text, "muted"))
            a.addStretch()
            a.addWidget(btn("↗", fn, "link"))
            num = label(str(n))
            num.setStyleSheet(f"font-size:30px;font-weight:700;color:{col};")
            c.addWidget(num)
        summaries = report_rows(info)
        highlights = panel(box, pad=14)
        self.section(highlights, summaries[0][0])
        for line in summaries[0][1]:
            highlights.addWidget(label(line, "", True))
        two = row(box)
        two.setAlignment(Qt.AlignTop)
        left = panel(two, stretch=3)
        self.section(left, "待办事项", "全部任务", self.tasks)
        jobs = [(x, k) for k in ("overdue", "within24h", "upcoming", "noDeadline") for x in due[k]]
        for t, k in jobs[:5]:
            self.task_line(
                left,
                t,
                {
                    "overdue": "已逾期",
                    "within24h": "24 小时内",
                    "upcoming": "七天内",
                    "noDeadline": "未设截止时间",
                }[k],
            )
        if not jobs:
            left.addWidget(label("七天内暂无待交事项", "muted"))
        if due["outsideWindow"]:
            left.addWidget(label(f"另有 {due['outsideWindow']} 项在七天后截止", "muted"))
        for t in info["reviews"]["tasks"][:3]:
            self.task_line(left, t, "待验收")
        left.addStretch()
        right = panel(two, stretch=2)
        self.section(right, "今日课程")
        for c in info["courses"]:
            right.addWidget(label(str(c.get("start", "")) + "  –  " + str(c.get("finish", "")), "muted"))
            right.addWidget(label(c["title"], "heading", True))
            if c.get("location"):
                right.addWidget(label(c["location"], "muted", True))
        if not info["courses"]:
            right.addWidget(label("今天暂无排课", "muted"))
        right.addStretch()
        wall = panel(box, "band")
        self.section(wall, "关注动态", "管理关注", self.watches)
        for item in info["watch"]["items"]:
            self.task_line(wall, item, item.get("issue") or names(item) or "本次检查无变化")
        if not info["watch"]["items"]:
            wall.addWidget(label("在任务详情中添加关注，后续可在这里查看变化。", "muted"))
        for heading, lines in summaries[1:]:
            extra = panel(box, pad=14)
            self.section(extra, heading)
            for line in lines:
                extra.addWidget(label(line, "", True))
        if info["watch"]["nextOffset"] is not None:
            box.addWidget(btn("下一批关注简报", lambda: self.home_batch(info["watch"]["nextOffset"])))
        if not info["complete"]:
            box.addWidget(
                label("部分栏目仅展示当前页，或检查不完整。请到对应页面继续查看。", "muted", True)
            )
        c = panel(box, pad=14)
        a = row(c)
        a.addWidget(label("快捷入口", "muted"))
        a.addStretch()
        for name, fn in [
            ("查找任务", self.tasks),
            ("检索附件", self.search),
            ("查看消息", self.messages),
        ]:
            a.addWidget(btn(name, fn))
        box.addStretch()

    def section(self, box, title, link=None, action=None):
        a = row(box)
        a.addWidget(label(title, "heading"))
        a.addStretch()
        if link:
            a.addWidget(btn(link + "  ›", action, "link"))

    def task_line(self, box, item, hint):
        a = row(box)
        tid = item.get("taskId") or item["id"]
        info = layout(gap=4)
        a.addLayout(info, 1)
        info.addWidget(label(f"#{tid}   " + item.get("title", "任务暂不可用"), "", True))
        info.addWidget(label(hint, "muted", True))
        a.addWidget(btn("详情", lambda: self.detail(tid), "link"))

    def planning(self):
        if not self.connected:
            return self.home()
        box = self.page("planning", "排期与周报",
                        "北京时间 · 仅查询本人可见数据。建议不会写入网站或发送给成员。",
                        lambda: run())
        form = panel(box)
        tools = [
            ("week", "教学周课表", "get_week_schedule"),
            ("tasks", "待交日历", "get_task_calendar"),
            ("people", "组会推荐", "find_meeting_slots"),
            ("planning", "个人任务排期", "plan_task_slots"),
            ("report", "工作记录详情", "get_work_record_detail"),
            ("watch", "工作历史", "get_work_history"),
            ("report", "个人周报草稿", "get_weekly_activity"),
        ]
        chooser = QComboBox()
        for icon, title, _ in tools:
            chooser.addItem(glyph(icon, "#087b6a"), title)
        chooser.setMinimumHeight(36)
        form.addWidget(chooser)
        fields = {}
        specs = {
            "week": ("教学周", "留空查本周"),
            "day": ("周内日期", "YYYY-MM-DD，留空查本周"),
            "start": ("起日", "YYYY-MM-DD"),
            "end": ("止日", "YYYY-MM-DD"),
            "member_ids": ("成员编号", "除本人外的内部编号，用空格分隔"),
            "task_ids": ("任务编号", "最多 3 项，用空格分隔。周报可留空，只汇总工作"),
            "minutes": ("分钟", "默认 60"),
            "work_id": ("工作编号", "从工作历史中查看编号"),
        }
        configs = [("week",), ("start",), ("member_ids", "start", "minutes"),
                   ("task_ids", "start", "minutes"), ("work_id",), ("start", "end"),
                   ("day", "task_ids")]
        for key, (caption, hint) in specs.items():
            line = row(form)
            field = entry(hint)
            name = label(caption)
            name.setFixedWidth(84)
            line.addWidget(name)
            line.addWidget(field, 1)
            fields[key] = (name, field)
        actions = row(form)
        submit = btn("查询", lambda: run(), "primary")
        more = btn("下一页", lambda: run(True))
        actions.addWidget(submit)
        actions.addWidget(more)
        actions.addStretch()
        output = QPlainTextEdit()
        output.setReadOnly(True)
        output.setMinimumHeight(225)
        output.setPlaceholderText("请选择查询内容。排期与组会查询默认从今天起 7 天。")
        box.addWidget(output, 1)
        def clear():
            self.banner.hide()
            output.clear()
            more.hide()
        def select_tool(index):
            from service import today
            from datetime import timedelta
            for key, (cap, field) in fields.items():
                cap.setVisible(key in configs[index])
                field.setVisible(key in configs[index])
                field.clear()
            if index == 5:
                fields["start"][1].setText(str(today() - timedelta(days=6)))
                fields["end"][1].setText(str(today()))
            if self.demo:
                for key, text in dict(work_id="5", task_ids="7", member_ids="2").items():
                    fields[key][1].setText(text)
            self.banner.hide()
            clear()
        def run(advance=False):
            index = chooser.currentIndex()
            tool = tools[index][2]
            args = {}
            try:
                for key in configs[index]:
                    raw = fields[key][1].text().strip()
                    if raw:
                        args[key] = ([int(n) for n in raw.split()] if key.endswith("_ids")
                                     else int(raw) if key in ("week", "minutes", "work_id") else raw)
                if advance:
                    args.update(more.property("params"))
            except ValueError:
                self.notice("请使用数字编号，多项用空格分隔。")
                return
            clear()
            def show(data):
                from henubci_mcp.schedule.reports import render
                output.setPlainText(render(tool, data))
                for source, target in [("nextOffset", "offset"), ("nextCursor", "cursor")]:
                    if data.get(source):
                        more.setProperty("params", {target: data[source]})
                        more.show()
            self.send(tool, args, show)
        for _, field in fields.values():
            field.textChanged.connect(clear)
            field.returnPressed.connect(lambda: run())
        chooser.currentIndexChanged.connect(select_tool)
        select_tool(0)

    def tasks(self, kind="todo", offset=0):
        def show(d):
            box = self.page(
                "tasks",
                "我的任务",
                "按本人工作台筛选，点击详情查看正文、附件、成果和验收。",
                lambda: self.tasks(kind, offset),
            )
            line = row(box)
            for name, k in [("待交", "todo"), ("24 小时内", "due"), ("待验收", "review")]:
                line.addWidget(
                    btn(name, lambda selected=k: self.tasks(selected), "primary" if kind == k else "")
                )
            line.addStretch()
            tid = entry("输入任务编号")
            tid.setMaximumWidth(150)
            line.addWidget(tid)

            def jump():
                if tid.text().isdecimal() and len(tid.text()) <= 15 and int(tid.text()) > 0:
                    self.detail(int(tid.text()))
                else:
                    self.notice("请输入有效的任务编号。")

            line.addWidget(btn("打开", jump))
            tid.returnPressed.connect(jump)
            box.addWidget(label(f"共 {d['total']} 项", "muted"))
            for item in d["tasks"]:
                c = panel(box)
                self.task_line(c, item, short_date(item.get("deadline")) or "未设截止时间")
            self.more(box, d["nextOffset"], lambda n: self.tasks(kind, n))
            if offset:
                box.addWidget(btn("返回首页", lambda: self.tasks(kind)))
            box.addStretch()

        self.send("list_tasks", dict(section=kind, offset=offset), show)

    def more(self, box, cursor, fn):
        if cursor:
            box.addWidget(btn("下一页", lambda: fn(cursor)))

    def detail(self, tid, before=None):
        def show(d):
            r = d["round"]
            box = self.page(
                "tasks",
                f"任务 #{tid}",
                f"第 {r['number']} 轮    ·    " + d["task"].get("publisher", ""),
                lambda: self.detail(tid, before),
            )
            c = panel(box)
            c.addWidget(label(r["title"], "heading", True))
            c.addWidget(label("截止时间    " + (short_date(r.get("deadline")) or "未设置"), "muted"))
            c.addWidget(label(r.get("description") or "无任务正文", "", True))
            if r.get("myAssignment"):
                c.addWidget(label("我的分工    " + r["myAssignment"], "", True))
            c.addWidget(
                label(
                    "执行人员    " + ("、".join(t["name"] for t in d["executors"]) or "暂无记录"),
                    "muted",
                    True,
                )
            )
            line = row(c)
            if d["watched"]:
                line.addWidget(btn("查看变化记录", lambda: self.history(tid)))
                line.addWidget(btn("取消关注", lambda: self.unwatch(tid)))
            else:
                line.addWidget(
                    btn(
                        "关注此任务",
                        lambda: self.send(
                            "watch_task", dict(task_id=tid, confirm=True), lambda _: self.detail(tid)
                        ),
                        "primary",
                    )
                )
            line.addWidget(btn("检索附件", lambda: self.search(str(tid))))
            line.addStretch()

            def files(rows):
                for f in rows:
                    if not f.get("arguments"):
                        c.addWidget(label("附件暂不可用", "muted"))
                        continue
                    a = row(c)
                    a.addWidget(label(f["name"], "", True), 1)
                    a.addWidget(btn("查看原文", lambda file=f: self.read_file(file), "link"))

            files(r["attachments"])
            box.addWidget(label("提交成果与验收", "heading"))
            if not d["submissions"]:
                box.addWidget(label("本页暂无提交记录", "muted"))
            for s in d["submissions"]:
                c = panel(box)
                state = {"returned": "已退回", "approved": "已通过", "pending": "待验收"}.get(
                    s["status"], s["status"]
                )
                c.addWidget(
                    label(
                        f"第 {s['roundNumber']} 轮  ·  版本 {s['version']}    {state}    {short_date(s.get('createdAt'))}",
                        "muted",
                    )
                )
                c.addWidget(label(s.get("body") or "无文字说明", "", True))
                if s.get("feedback"):
                    c.addWidget(label("验收意见    " + s["feedback"], "", True))
                files(s["attachments"])
            self.more(box, d.get("nextBefore"), lambda n: self.detail(tid, n))
            box.addStretch()

        self.send("detail", dict(task_id=tid, before=before), show)

    def read_file(self, f, cursor=None):
        def view(data):
            text = "\n\n".join(s["label"] + "\n" + s["text"] for s in data["sections"])
            if data.get("issues"):
                text += "\n部分内容未能识别。"
            self.reader(
                f["name"],
                text or "未提取到文字。",
                more=(lambda: self.read_file(f, data["next"])) if data["next"] else None,
            )

        self.send("read_attachment_text", dict(f["arguments"], **(cursor or {})), view)

    def unwatch(self, tid):
        if (
            QMessageBox.question(
                self, "取消关注", f"取消关注 #{tid} 并删除它在本机的关注历史？原有任务检查基线保留。"
            )
            == QMessageBox.Yes
        ):
            self.send("unwatch_task", dict(task_id=tid, confirm=True), lambda _: self.watches())

    def watches(self, offset=0, advance=False):
        def show(d):
            box = self.page(
                "watch",
                "关注动态",
                "对比上次记录的内容。刷新仅查看差异，点击「记录本页检查」才会更新关注基线。",
                lambda: self.watches(offset),
            )
            a = row(box)
            a.addWidget(label(f"已关注 {d['total']} / 30 项", "muted"))
            a.addStretch()
            a.addWidget(btn("从任务添加", self.tasks))
            if d["items"]:
                a.addWidget(btn("记录本页检查", lambda: self.watches(offset, True), "primary"))
            if not d["items"]:
                box.addWidget(label("暂无关注。打开任务详情即可关注。", "muted"))
            for t in d["items"]:
                tid = t["taskId"]
                c = panel(box)
                hint = t.get("issue") or names(t) or "未发现变化"
                self.task_line(c, t, hint)
                line = row(c)
                if not t.get("issue"):
                    line.addWidget(
                        label(
                            ("已记录  " + short_date(t["checkedAt"]))
                            if t["saved"]
                            else ("上次记录  " + short_date(t["since"])),
                            "muted",
                        )
                    )
                    line.addStretch()
                    line.addWidget(btn(f"历史  {t['events']}", lambda i=tid: self.history(i)))
                line.addWidget(btn("取消关注", lambda i=tid: self.unwatch(i), "link"))
            self.more(box, d["nextOffset"], self.watches)
            if offset:
                box.addWidget(btn("返回首页", self.watches))
            box.addStretch()

        self.send("check_watched_tasks", dict(offset=offset, advance=advance), show)

    def history(self, tid):
        def show(d):
            self.reader(
                f"#{tid}  关注历史",
                "\n\n".join(short_date(t["at"]) + "    " + names(t) for t in d["events"])
                or "尚未记录到变化。",
            )

        self.send("get_watch_history", dict(task_id=tid), show)

    def messages(self, before=None, unread=True):
        def show(d):
            box = self.page(
                "messages",
                "消息中心",
                "仅查询本人消息。查看不会标记已读。",
                lambda: self.messages(before, unread),
            )
            a = row(box)
            a.addWidget(btn("未读", self.messages, "primary" if unread else ""))
            a.addWidget(btn("全部", lambda: self.messages(None, False), "" if unread else "primary"))
            a.addStretch()
            for m in d["messages"]:
                c = panel(box)
                c.addWidget(label(m.get("title", "通知"), "heading", True))
                c.addWidget(label(m["message"] + ("…" if m.get("truncated") else ""), "", True))
                line = row(c)
                line.addWidget(label(short_date(m.get("createdAt")), "muted"))
                line.addStretch()
                if m.get("taskId"):
                    line.addWidget(btn("查看任务", lambda i=m["taskId"]: self.detail(i), "link"))
            if not d["messages"]:
                box.addWidget(label("没有符合条件的消息", "muted"))
            self.more(box, d.get("nextBefore"), lambda n: self.messages(n, unread))
            box.addStretch()

        self.send("get_task_notifications", dict(unread=unread, before=before), show)

    def search(self, ids=None):
        box = self.page(
            "search",
            "附件检索",
            "从任务要求和历史成果中查找关键字，点击命中项可定位到原文。",
            lambda: self.search(self.ids.text()),
        )
        c = panel(box)
        a = row(c)
        self.ids = entry("任务编号，用空格分隔")
        self.ids.setText(ids if ids is not None else ("7 9" if self.demo else ""))
        self.keyword = entry("搜索关键词")
        if self.demo:
            self.keyword.setText("实验")
        self.ocr = QCheckBox("本机 OCR")
        a.addWidget(self.ids, 2)
        a.addWidget(self.keyword, 3)
        a.addWidget(self.ocr)
        a.addWidget(btn("检索", self.run_search, "primary"))
        self.keyword.returnPressed.connect(self.run_search)
        self.ids.returnPressed.connect(self.run_search)
        self.results = QWidget()
        box.addWidget(self.results)
        self.items = layout(self.results, gap=12)
        self.items.addWidget(label("输入 1 至 10 个任务编号。未开启 OCR 时只查文字层。", "muted", True))
        box.addStretch()

    def run_search(self):
        ids = re.split(r"[,，\s]+", self.ids.text().strip())
        keyword = self.keyword.text().strip()
        if (
            len(ids) > 10
            or any(not t.isdecimal() or len(t) > 15 or not int(t) for t in ids)
            or not 1 <= len(keyword) <= 100
        ):
            return self.notice("请填写 1 至 10 个有效任务编号，关键词为 1 至 100 个字符。")
        args = dict(
            task_ids=list(map(int, ids)), keyword=keyword, ocr="auto" if self.ocr.isChecked() else "off"
        )
        self.get_results(args)

    def get_results(self, args):
        def show(d):
            while self.items.count():
                w = self.items.takeAt(0).widget()
                w.hide()
                w.deleteLater()
            msg = f"本批命中 {len(d['matches'])} 次    ·    读取 {d['sections']} 节"
            if d["next"]:
                msg += "    ·    还有后续结果"
            self.items.addWidget(label(msg, "muted"))
            if d["issues"]:
                problems = [
                    f"#{i.get('taskId')}  {i.get('name', '附件')}  第 {i.get('section', '?')} 节"
                    for i in d["issues"][:5]
                ]
                self.items.addWidget(
                    label(
                        f"{len(d['issues'])} 处未能读取或识别，可能漏检。  " + "、".join(problems),
                        "alert",
                        True,
                    )
                )
            for hit in d["matches"]:
                c = panel(self.items)
                a = row(c)
                a.addWidget(
                    label(f"#{hit['taskId']}   {hit['name']}    ·    {hit['label']}", "heading", True), 1
                )
                a.addWidget(btn("定位原文", lambda h=hit: self.locate(h, args), "link"))
                c.addWidget(label(hit["snippet"], "", True))
                c.addWidget(label("任务要求" if hit["source"] == "task" else "历史成果", "muted"))
            if d["next"]:
                self.items.addWidget(btn("下一批结果", lambda: self.get_results(dict(args, **d["next"]))))
            self.scroll.verticalScrollBar().setValue(0)

        self.send("search", args, show)

    def locate(self, h, args):
        ref = dict(
            h["arguments"],
            start=h["section"],
            position=h["offset"],
            keyword=args["keyword"],
            ocr=args["ocr"],
        )
        self.send("locate", ref, lambda d: self.reader(h["name"] + "    ·    " + h["label"], **d))

    def reader(self, title, text, start=None, length=0, more=None):
        dialog = QDialog(self)
        dialog.setWindowTitle("原文与记录")
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.setWindowModality(Qt.WindowModal)
        dialog.resize(665, 468)
        box = layout(dialog, pad=20)
        box.addWidget(label(title, "heading", True))
        edit = QPlainTextEdit()
        edit.setReadOnly(True)
        edit.setPlainText(text)
        box.addWidget(edit)
        if start is not None:
            cursor = edit.textCursor()
            cursor.setPosition(len(text[:start].encode("utf-16-le")) // 2)
            cursor.setPosition(
                len(text[: start + length].encode("utf-16-le")) // 2, QTextCursor.KeepAnchor
            )
            fmt = QTextCharFormat()
            fmt.setBackground(QColor("#ffe18a"))
            cursor.mergeCharFormat(fmt)
            cursor.clearSelection()
            edit.setTextCursor(cursor)
            edit.centerCursor()
        buttons = row(box)
        buttons.addStretch()
        if more:
            buttons.addWidget(btn("继续阅读", lambda: (dialog.accept(), more())))
        buttons.addWidget(btn("关闭", dialog.accept, "primary"))
        dialog.show()

    def settings(self):
        def show(d):
            st = d["status"]
            self.set_state(st["connected"] and st["version"] == VERSION)
            box = self.page(
                "settings",
                "连接与统计",
                "查询仅在你操作时发起。关闭窗口后，可从菜单栏重新打开。"
                if self.tray
                else "当前系统托盘不可用，关闭窗口将退出。",
                self.settings,
            )
            c = panel(box)
            self.section(c, "本机服务")
            for key, val in [
                (
                    "运行模式",
                    "离线演示"
                    if self.demo
                    else (
                        "本窗口管理"
                        if self.session.stack
                        else "其他窗口管理"
                        if self.connected
                        else "未连接"
                    ),
                ),
                ("本机版本", VERSION),
                ("登录版本", st.get("version") if st["connected"] else "未连接"),
                ("注册工具", f"{d['tools']} 项"),
                ("OCR 引擎", d["engine"] or "未启用"),
                ("会话索引", str(d["cache"].get("indexSections", 0)) + " 节"),
                ("临时预览", str(d["cache"].get("previewCount", 0)) + " 个"),
            ]:
                a = row(c)
                a.addWidget(label(key, "muted"))
                a.addStretch()
                a.addWidget(label(str(val)))
            if self.connected and self.session.stack and self.tray:
                auto = QCheckBox("本次登录期间每 15 分钟检查一批关注任务并提示")
                auto.setChecked(self.monitor.isActive())
                auto.toggled.connect(self.monitor_change)
                c.addWidget(auto)
                c.addWidget(
                    label("每批最多 3 项，依次轮询。提示不含任务内容，退出登录后停止。", "muted", True)
                )
            if self.connected:
                c.addWidget(btn("清理预览与会话索引", self.clear_cache))
            c = panel(box)
            self.section(c, "近七天工具调用")
            for name, count, success, ms in d["stats"]:
                if name in TOOLS:
                    c.addWidget(
                        label(
                            f"{name}     {count} 次    ·    成功率 {success:.1f}%    ·    平均 {ms:.0f} ms",
                            "muted",
                        )
                    )
            if not d["stats"]:
                c.addWidget(
                    label("离线演示不读取本人统计。" if self.demo else "还没有统计记录。", "muted")
                )
            box.addStretch()

        self.send("settings", {}, show)

    def clear_cache(self):
        if (
            QMessageBox.question(self, "清理会话缓存", "确定清理当前预览与全文索引？保留下载和关注记录。")
            == QMessageBox.Yes
        ):
            self.send("clear_preview_cache", dict(confirm=True), lambda _: self.settings())


def main():
    os.chdir(Path(__file__).resolve().parents[2])
    os.umask(0o077)
    app = QApplication(sys.argv)
    app.setApplicationName("HenuBCI MCP")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    app.setQuitOnLastWindowClosed(False)
    demo = "--demo" in sys.argv
    if not demo and Path.cwd().stat().st_mode & 0o077:
        QMessageBox.warning(None, "HenuBCI", "请先将安装目录设为仅本人可访问（chmod 700）。")
        return 1
    lock = QLockFile(".desktop-demo.lock" if demo else ".desktop-personal.lock")
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        QMessageBox.information(None, "HenuBCI", "控制中心已启动，请点击菜单栏中的波形图标。")
        return 0
    win = Center(demo)
    app.aboutToQuit.connect(win.shutdown)
    # Deliver process shutdown signals via the Qt loop, including while hidden.
    heartbeat = QTimer(app)
    heartbeat.timeout.connect(lambda: None)
    heartbeat.start(350)
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: QTimer.singleShot(0, win.quit_app))
    win.show()
    win.raise_()
    win.activateWindow()
    try:
        return app.exec()
    finally:
        lock.unlock()


if __name__ == "__main__":
    sys.exit(main())
