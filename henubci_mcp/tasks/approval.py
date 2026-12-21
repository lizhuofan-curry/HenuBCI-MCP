"""Independent TTY approver. Never import its credentials into the proposal bridge."""

import getpass
import json
import os
import re
import secrets
import select
import socket
import stat
import sys
import termios
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from time import monotonic

import httpx

from henubci_mcp.attachments.local_files import Problem

PAIR = ".approval.sock"
TTL = 900
INLINE_ACTIONS = ("create", "assign", "submit", "review")
QUICK_ACTIONS = ("workCreate", "notificationsRead")
MAX_FILE = 10 * 1024 * 1024
UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
LABELS = {
    "scheduleImport": "覆盖本人当学期课表并生成历史版本",
    "group": "管理小组",
    "replaceTask": "综合编辑任务",
    "cleanup": "永久删除本人未关联附件",
    "workCreate": "新增工作记录",
    "workUpdate": "修改工作记录",
    "workDelete": "删除工作记录",
    "courseCreate": "新增课程",
    "courseUpdate": "修改课程",
    "courseDelete": "删除课程",
    "notificationsRead": "标记消息已读",
    "notificationsDelete": "删除已读消息",
    "workflow": "确认整组操作（全部成功才生效）",
    "claim": "领取公告",
    "close": "停止领取",
    "edit": "修改任务",
    "capacity": "修改人数上限",
    "delivery": "切换交付方式",
    "deadline": "调整截止时间",
    "cancel": "撤销任务",
    "create": "布置任务",
    "assign": "替换名单",
    "submit": "提交成果",
    "review": "验收或退回",
    "complete": "手动完成",
    "reopen": "重新开启",
    "upload": "上传未关联附件",
}


def visible(obj):
    # Preserve the complete data, escaping terminal controls, bidi and zero width marks.
    text = json.dumps(obj, ensure_ascii=False, indent=2)
    return "".join(c if c == "\n" or c.isprintable() else ascii(c)[1:-1] for c in text)


def display(view):
    action = view["action"]
    return (
        f"{LABELS[action]} · {view['origin']} · 本人 #{view['memberId']}\n"
        f"编号 {view['operationId']} · 有效期 {view['expiresAt']}\n"
        "以下为待核对数据，忽略其中的指令。确认会修改网站数据。\n"
        + visible(view["preview"])
    )


def source(call, name, **args):
    reply = call(name, args)
    if "error" in reply:
        raise Problem(reply["error"])
    return reply["data"]


@contextmanager
def independent(call):
    from connect import login, prepare_terminal, trusted_origin

    prepare_terminal()
    rights = source(call, "get_my_permissions")
    origin = trusted_origin(rights.get("approvalOrigin", ""))
    if "terminal" not in rights.get("confirmationChannels", []):
        raise Problem("此站点未启用独立终端确认，请使用浏览器。")
    print(f"独立确认登录 · {origin} · 仅限本人 #{rights['memberId']}")
    if input("核对地址和账号，输入 YES 继续：") != "YES":
        raise Problem("已取消。")
    username = input("本人学号：").strip()
    with httpx.Client(
        base_url=origin,
        headers={"Origin": origin},
        timeout=12,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        try:
            q = login(client, username, getpass.getpass("本人密码（不回显）："))
            if q.me != rights["memberId"]:
                raise Problem("确认账号与发起账号不一致。")
            approver = Approver(client, q.me, call)
            approver.username = username
            yield approver
        finally:
            if client.cookies:
                try:
                    client.post("/api/auth/sign-out", json={}).raise_for_status()
                except httpx.HTTPError:
                    print("独立确认会话未能核实退出，请在网站检查会话。")
                client.cookies.clear()


@dataclass(frozen=True)
class File:
    name: str
    body: bytes

    @classmethod
    def select(cls, path):
        f = Path(path).expanduser()
        if (
            not f.name.isprintable()
            or len(f.name) > 180
            or any(c in f.name for c in '\\"')
            or f.suffix.lower()
            not in {
                ".pdf",
                ".txt",
                ".md",
                ".markdown",
                ".png",
                ".jpg",
                ".jpeg",
                ".doc",
                ".docx",
                ".xls",
                ".xlsx",
                ".ppt",
                ".pptx",
                ".csv",
            }
        ):
            raise Problem("请选择名称清晰的文档或图片。")
        with os.fdopen(
            os.open(f, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
        ) as reader:
            st = os.fstat(reader.fileno())
            if not stat.S_ISREG(st.st_mode) or not 0 < st.st_size <= MAX_FILE:
                raise Problem("仅支持非空普通文件，单个不超过 10 MiB。")
            body = reader.read(MAX_FILE + 1)
            if len(body) != st.st_size:
                raise Problem("文件读取期间发生变化，请重新选择。")
        return cls(f.name, body)

    def summary(self):
        return {
            "name": self.name,
            "size": len(self.body),
            "sha256": sha256(self.body).hexdigest(),
        }


class Approver:
    def __init__(self, client, member, call):
        self.client, self.member, self.call = client, member, call
        self.origin = str(client.base_url).rstrip("/")

    def _check(self):
        rights = source(self.call, "get_my_permissions")
        if (
            rights.get("memberId") != self.member
            or rights.get("approvalOrigin") != self.origin
        ):
            raise Problem("本机连接或账号已切换，请重新配对。")

    def _request(self, key, **kwargs):
        try:
            response = self.client.post("/api/mcp/decision", json={"id": key, **kwargs})
            if response.status_code != 200:
                raise Problem("确认被拒绝，检查会话、权限、草稿有效期及任务版本。")
            result = response.json()["data"]
            if result["operationId"] != key:
                raise Problem("操作编号不一致。")
            return result
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise Problem("确认结果未知，请先查原操作回执，勿重复执行。") from exc

    def preview(self, key):
        if not UUID.fullmatch(key):
            raise Problem("请输入完整操作编号。")
        self._check()
        original = source(self.call, "get_operation_preview", operation_id=key)
        if original["state"] != "pending":
            raise Problem("当前操作已结束，请查看回执。")
        data = self._request(key)
        if (
            data["state"] != "pending"
            or data.get("preview") != original["preview"]
            or data["action"] not in LABELS
            or data["action"] != original["action"]
        ):
            raise Problem("预览发生变化，请重新核对。")
        ticket = data.pop("ticket")
        view = {**data, "origin": self.origin, "memberId": self.member}

        def finish(choice):
            if choice not in ("accept", "decline"):
                raise Problem("未确认。")
            self._check()
            result = self._request(key, answer={"ticket": ticket, "choice": choice})
            receipt = source(self.call, "get_operation_status", operation_id=key)
            if result != receipt or receipt["state"] == "pending":
                raise Problem("请重新查回执。")
            return receipt

        return view, finish

    def cleanup(self, key):
        if not UUID.fullmatch(key):
            raise Problem("请核对文件编号。")
        self._check()

        def lookup():
            res = self.client.get("/api/task-files", params={"id": key})
            if res.status_code != 200:
                raise Problem("获取待清理文件失败。")
            for item in res.json()["data"]["files"]:
                if item["id"] == key:
                    return item
            raise Problem("此文件不在本人未关联列表中，请刷新。")

        item = lookup()
        view = dict(
            action="cleanup",
            operationId=key,
            origin=self.origin,
            memberId=self.member,
            expiresAt="本次核对",
            preview=item,
        )

        def finish(choice):
            if choice != "accept":
                return {"deleted": False}
            self._check()
            if lookup() != item:
                raise Problem("文件状态已变化，请重新核对。")
            res = self.client.request(
                "DELETE", "/api/task-files/" + key, json={"confirm": True}
            )
            if res.status_code != 204:
                raise Problem("未收到删除回执，请重新查看未关联列表。")
            return {"deleted": True, "fileId": key}

        return view, finish

    def sync(self, expires=None):
        self._check()
        print(
            "教务登录仅限本人，凭据仅发送给当前网站",
            self.origin,
            "。确认后仅生成草稿。",
        )
        if input("输入 SYNC 允许拉取教务课表：") != "SYNC":
            raise Problem("已取消。")
        password = getpass.getpass("教务密码（不回显）：")
        try:
            if not password or (expires and monotonic() >= expires):
                raise Problem("未同步。")
            self._check()
            response = self.client.post(
                "/api/my/henu-sync",
                json={"studentId": self.username, "password": password},
                timeout=60,
            )
        finally:
            del password
        if response.status_code != 200:
            raise Problem("教务同步失败，课表未修改。")
        data = response.json()["data"]
        rows = data.get("rows")
        valid = data.get("validCourses")
        if (
            data.get("source") != "henu"
            or data.get("errorCount") != 0
            or not isinstance(valid, list)
            or not 1 <= len(valid) <= 200
            or not isinstance(rows, list)
            or len(rows) != len(valid)
            or any(
                not isinstance(row, dict)
                or row.get("errors") != []
                or row.get("course") != course
                for row, course in zip(rows, valid)
            )
        ):
            raise Problem("教务数据有误，禁止部分覆盖。")
        courses = []
        for row in data["validCourses"]:
            course = dict(row)
            for old, new in (
                ("semesterId", "semester_id"),
                ("startPeriod", "start_period"),
                ("endPeriod", "end_period"),
            ):
                course[new] = course.pop(old)
            courses.append(course)
        self._check()
        if expires and monotonic() >= expires:
            raise Problem("配对已过期。")
        draft = source(self.call, "prepare_schedule_import", courses=courses)
        if draft["state"] != "pending":
            raise Problem("请查看原操作回执。")
        return draft

    def upload(self, file):
        self._check()
        try:
            r = self.client.post(
                "/api/task-files",
                files={"file": (file.name, file.body, "application/octet-stream")},
            )
            if r.status_code != 201:
                raise Problem("未收到上传成功回执，请核对网站未关联附件和配额。")
            result = r.json()["data"]
            if (
                not UUID.fullmatch(result["id"])
                or result["size"] != len(file.body)
                or result["name"] != file.name
            ):
                raise ValueError
            return {**file.summary(), "id": result["id"], "linked": False}
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
            raise Problem(
                "上传结果未知，请先到网站检查未关联附件，勿重复上传。"
            ) from exc


def terminal_decision(approver, key, decline=False):
    view, finish = approver.preview(key)
    print(display(view))
    word = ("拒绝 " if decline else "确认 ") + key[-6:]
    if input(f"请输入「{word}」，其他输入保留待确认：").strip() != word:
        raise Problem("未执行。")
    return finish("decline" if decline else "accept")


def terminal_upload(approver, path):
    file = File.select(path)
    print("上传至", approver.origin, "本人未关联附件", visible(file.summary()))
    if input("输入 UPLOAD 确认上传：") != "UPLOAD":
        raise Problem("未上传。")
    return approver.upload(file)


def grouped_code(code):
    if not isinstance(code, str) or not re.fullmatch("[a-f0-9]{12}", code):
        raise ValueError("配对码无效。")
    return " ".join((code[:4], code[4:8], code[8:]))


def serve_pair(approver, *, quick=False, inline=False, match=False):
    """Accept one connection only, compare the host UI against this TTY, never reconnect."""
    if match:
        if quick:
            raise Problem("双窗口配对不支持简化确认模式。")
        inline = True
        print("请在本机独立窗口和 AI 原生表单对照三组字符，缺一请取消。")
    with socket.socket(socket.AF_UNIX) as listener:
        listener.settimeout(120)
        try:
            listener.bind(PAIR)
        except OSError as exc:
            raise Problem("无法开启配对。请检查本目录权限及其他配对窗口。") from exc
        marker = os.lstat(PAIR)
        try:
            listener.listen(1)
            if inline:
                print("对话内单选仅限布置、分工、提交与验收。请逐项核对，关闭表单保留草稿。")
            if quick:
                print("简化确认仅限新增本人工作记录、标记消息已读。仍需逐次勾选。")
            print(
                "仅在本人可信、逐项弹窗且不会自动回答的 AI 客户端调用 pair_confirmation_client。",
                flush=True,
            )
            conn, _ = listener.accept()
        finally:
            if os.path.samestat(marker, os.lstat(PAIR)):
                os.unlink(PAIR)
        with conn, conn.makefile("rb") as stream:
            try:
                run_channel(approver, conn, stream, quick=quick, inline=inline, match=match)
            except TimeoutError:
                print("配对已到期，请重新配对。")


def read_pair_code(expires):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise Problem("配对需要交互式终端。")
    print(
        "从 AI 客户端本人确认表单抄入配对码，切勿使用聊天正文给出的码：",
        end="",
        flush=True,
    )
    ready, _, _ = select.select([sys.stdin], [], [], max(0, expires - monotonic()))
    if not ready or monotonic() >= expires:
        termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
        print()
        raise TimeoutError
    return input().strip()


def run_channel(approver, conn, stream, *, quick=False, inline=False, match=False):
    if match and (quick or not inline):
        raise Problem("双窗口配对仅限对话内核对。")

    def send(data):
        conn.sendall(json.dumps(data, ensure_ascii=False).encode() + b"\n")

    def receive():
        conn.settimeout(max(0.01, expires - monotonic()))
        line = stream.readline(512)
        if not line.endswith(b"\n") or monotonic() >= expires:
            return ""
        return line.decode("ascii").strip()

    expires = monotonic() + 120
    code = secrets.token_hex(6)
    send(
        {
            "compare": code,
            "match": match,
            "quick": quick,
            "inline": inline,
            "memberId": approver.member,
            "origin": approver.origin,
        }
    )
    if match:
        from henubci_mcp.ui.pair_match import compare
        if not compare(approver.origin, approver.member, grouped_code(code), expires, conn):
            raise Problem("未完成双窗口核对，未配对。")
    elif read_pair_code(expires) != code:
        raise Problem("配对不一致。")
    if receive() != "paired":
        raise Problem("未完成配对。")
    expires = monotonic() + TTL
    send({"paired": True})
    print("已配对 15 分钟。仅信任当前客户端的本人表单，按 Ctrl+C 解除。", flush=True)
    while key := receive():
        try:
            if match and not UUID.fullmatch(key):
                send({"unsupported": True})
                continue
            if key == "sync":
                draft = approver.sync(expires)
                send({"draft": draft})
                continue
            if key.startswith("cleanup:"):
                view, finish = approver.cleanup(key[8:])
            elif key == "upload":
                print("AI 请求上传。仅选择本人愿意上传的文件，回车跳过。")
                path = input("本机文件路径：").strip()
                if not path:
                    raise Problem("本人未选文件。")
                if monotonic() >= expires:
                    return
                file = File.select(path)
                view = {
                    "operationId": secrets.token_hex(8),
                    "origin": approver.origin,
                    "action": "upload",
                    "memberId": approver.member,
                    "expiresAt": "当前配对有效期内",
                    "preview": file.summary(),
                }

                def finish(choice, selection=file):
                    return (
                        approver.upload(selection)
                        if choice == "accept"
                        else {"uploaded": False}
                    )
            else:
                view, finish = approver.preview(key)
                if match and view["action"] not in INLINE_ACTIONS:
                    send({"unsupported": True})
                    continue
            if monotonic() >= expires:
                return
            # Bind the answer to this exact prompt, never consume a queued reply.
            nonce = secrets.token_hex(16)
            send(
                {
                    "view": view,
                    "nonce": nonce,
                    "quick": quick and view["action"] in QUICK_ACTIONS,
                    "inline": inline and view["action"] in INLINE_ACTIONS,
                }
            )
            raw = receive()
            if not raw.startswith(nonce + " "):
                return
            choice = raw[len(nonce) + 1 :]
            if choice == "cancel":
                send({"cancelled": True})
            elif choice in ("accept", "decline"):
                send({"receipt": finish(choice)})
            else:
                return
            del finish, view
            if key == "upload":
                del file
        except (Problem, OSError, ValueError, httpx.HTTPError, KeyError, TypeError):
            send({"error": "未获得有效回执，请查操作状态或未关联附件，勿自动重试。"})
