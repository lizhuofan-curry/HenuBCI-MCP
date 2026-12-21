"""Optional local comparison window. Never loaded by the MCP proposal process."""
from time import monotonic
import select
import socket

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QLabel, QVBoxLayout,
)


def compare(origin, member, grouped, expires, conn):
    app = QApplication.instance() or QApplication(["HenuBCI"])
    dialog = QDialog()
    dialog.setWindowTitle("HenuBCI · 本机独立配对")
    dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(24, 20, 24, 20)
    layout.setSpacing(14)

    def label(text):
        item = QLabel()
        item.setTextFormat(Qt.TextFormat.PlainText)
        item.setText(text)
        layout.addWidget(item)
        return item

    label(f"{origin}  ·  本人 #{member}")
    label("请对照 AI 客户端原生配对表单中的三组字符。\n若只在聊天正文看见号码，请取消。")
    code = label(grouped)
    code.setStyleSheet("font: bold 23pt monospace; letter-spacing: 2px;")
    label("仅限本次连接，最长 15 分钟。\n布置、分工、提交与验收仍需分别确认。")
    check = QCheckBox("站点、本人编号和三组字符均一致")
    layout.addWidget(check)
    countdown = label("")
    buttons = QDialogButtonBox(QDialogButtonBox.Cancel | QDialogButtonBox.Ok)
    yes = buttons.button(QDialogButtonBox.Ok)
    yes.setText("仅配对此连接")
    yes.setEnabled(False)
    yes.setAutoDefault(False)
    cancel = buttons.button(QDialogButtonBox.Cancel)
    cancel.setText("取消")
    cancel.setDefault(True)
    check.toggled.connect(yes.setEnabled)
    buttons.rejected.connect(dialog.reject)
    buttons.accepted.connect(dialog.accept)
    layout.addWidget(buttons)

    def tick():
        remaining = expires - monotonic()
        lost = False
        try:
            if select.select([conn], [], [], 0)[0]:
                lost = not conn.recv(1, socket.MSG_PEEK)
        except (OSError, ValueError):
            lost = True
        if lost or remaining <= 0:
            dialog.reject()
        countdown.setText(f"核对剩余 {max(0, int(remaining))} 秒")

    timer = QTimer(dialog)
    timer.timeout.connect(tick)
    timer.start(250)
    dialog.adjustSize()
    area = app.primaryScreen().availableGeometry()
    dialog.move(area.right() - dialog.width() - 20, area.top() + 36)
    QTimer.singleShot(0, tick)
    try:
        return (dialog.exec() == QDialog.Accepted and check.isChecked()
                and monotonic() < expires)
    finally:
        timer.stop()
        dialog.deleteLater()
