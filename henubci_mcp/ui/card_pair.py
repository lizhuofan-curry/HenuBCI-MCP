"""Optional standalone desktop approver. No password or decision RPC on the source socket."""
from contextlib import closing
import os
from time import monotonic

import httpx
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QDialogButtonBox,
                               QFormLayout, QLabel, QLineEdit, QMessageBox)

from connect import login, trusted_origin
from henubci_mcp.tasks.approval import Approver, serve_pair
from henubci_mcp.tasks.card_bridge import Source, directory


def window():
    dialog = QDialog()
    dialog.setWindowTitle("HenuBCI · 远程草稿对话配对")
    layout = QFormLayout(dialog)
    layout.setContentsMargins(24, 24, 24, 24)
    layout.setSpacing(14)
    layout.addRow(QLabel("先连接受信任的 AI 客户端并授权业务草稿。\n"
                         "请自行核对网站地址。独立登录只用于本人确认。"))
    channel = QLineEdit("codex")
    origin = QLineEdit("https://schedule.henubci.cn")
    user, password = QLineEdit(), QLineEdit()
    password.setEchoMode(QLineEdit.Password)
    layout.addRow("通道名", channel)
    layout.addRow("网站地址", origin)
    layout.addRow("本人学号", user)
    layout.addRow("密码", password)
    check = QCheckBox("我已核对网站和通道，客户端不会自动回答表单")
    layout.addRow(check)
    buttons = QDialogButtonBox(QDialogButtonBox.Cancel | QDialogButtonBox.Ok)
    accept = buttons.button(QDialogButtonBox.Ok)
    accept.setText("独立登录并等待配对")
    accept.setEnabled(False)
    accept.setAutoDefault(False)
    check.toggled.connect(accept.setEnabled)
    buttons.button(QDialogButtonBox.Cancel).setDefault(True)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addRow(buttons)
    if dialog.exec() != QDialog.Accepted or not check.isChecked():
        return
    try:
        folder = directory(channel.text().strip())
        target = trusted_origin(origin.text())
        with closing(Source(folder)) as call:
            rights = call("get_my_permissions", {})["data"]
            if (rights["approvalOrigin"] != target or rights.get("canPrepare") is not True
                    or "paired-client" not in rights["confirmationChannels"]):
                raise ValueError()
            with httpx.Client(base_url=target, timeout=12, trust_env=False, follow_redirects=False,
                              headers={"Origin":target}) as client:
                try:
                    me = login(client, user.text().strip(), password.text()).me
                    password.clear()
                    if me != rights["memberId"]:
                        raise ValueError()
                    active = QDialog()
                    active.setWindowTitle("HenuBCI · 对话配对")
                    row = QFormLayout(active)
                    status = QLabel()
                    row.addRow(status)
                    done = QDialogButtonBox(QDialogButtonBox.Close)
                    done.button(QDialogButtonBox.Close).setText("断开并退出独立登录")
                    done.rejected.connect(active.reject)
                    row.addRow(done)
                    displayed = False

                    def poll(expires):
                        nonlocal displayed
                        status.setText(f"{target}  ·  本人 #{me}  ·  {folder.name}\n"
                                       f"请回到 AI 对话核对。剩余 {max(0,int(expires-monotonic()))} 秒")
                        if not displayed:
                            active.show()
                            displayed = True
                        QApplication.processEvents()
                        return active.isVisible()

                    try:
                        serve_pair(Approver(client, me, call), match=True, poll=poll,
                                   pair_path=str(folder/"pair.sock"), ready=waiting)
                    finally:
                        active.close()
                finally:
                    if client.cookies:
                        client.post("/api/auth/sign-out", json={}).raise_for_status()
                        client.cookies.clear()
    except TimeoutError:
        password.clear()
    except Exception:
        password.clear()
        QMessageBox.warning(None,"HenuBCI","连接未完成或已中断。请检查通道名、原授权、站点和账号。"
                            "如已核对过草稿，请查原编号回执，勿重复提交。")


def waiting(listener):
    """Keep Qt responsive while waiting for the host to initiate pairing."""
    from PySide6.QtCore import QTimer
    import select
    info = QMessageBox(QMessageBox.Information, "HenuBCI · 等待连接",
                       "请在相应 AI 会话发起配对。请在两分钟内核对两边的字符。\n"
                       "配对后仅限该连接，15 分钟后自动解除。", QMessageBox.Cancel)
    timer = QTimer(info)
    timer.setInterval(200)
    timer.timeout.connect(lambda: info.accept() if select.select([listener],[],[],0)[0] else None)
    timer.start()
    timeout = QTimer(info)
    timeout.setSingleShot(True)
    timeout.timeout.connect(info.reject)
    timeout.start(120000)
    accepted = info.exec() == QDialog.Accepted
    timer.stop()
    timeout.stop()
    if not accepted:
        raise TimeoutError()
    listener.settimeout(1)


if __name__ == "__main__":
    os.umask(0o077)
    app = QApplication(["HenuBCI"])
    app.setQuitOnLastWindowClosed(False)
    window()
