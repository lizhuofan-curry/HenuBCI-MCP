"""Interactive single-account bridge. Run separately, never as a model tool."""

from contextlib import contextmanager
from copy import copy
import errno
try:
    import fcntl
except ImportError:
    fcntl = None
import socket
import threading
import getpass
import warnings
import json
import os
import re
import time
from pathlib import Path
import socketserver
import stat
import sys
import httpx
from henubci_mcp.runtime.ipc import (
    LOOPBACK_FILE,
    loopback_bridge,
    preferred_transport,
    probe_loopback,
)
from service import Queries, Problem, dispatch

SOCK = ".personal.sock"


def trusted_origin(value):
    """Only accept a bare HTTPS origin from the local operator."""
    value = value.strip().rstrip("/")
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", value):
        raise Problem("请输入可信的 HTTPS 服务地址，不含路径、账号或查询参数。")
    return value


def explain_failure(exc):
    if isinstance(exc,httpx.TimeoutException):
        return "站点响应超时。请先查操作回执，再检查网络。"
    if isinstance(exc,httpx.ConnectError):
        return "无法连接站点，请检查域名、网络及 HTTPS 证书。"
    if isinstance(exc,httpx.HTTPStatusError):
        return f"网站返回 HTTP {exc.response.status_code}，请核对服务和会话状态。"
    if isinstance(exc,httpx.HTTPError):
        return "网络请求中断，请检查站点和网络。"
    return "数据格式校验失败，请运行 doctor 并核对站点和客户端版本。"


def login(client, username, password, *, chat=False, library=False):
    try:
        return _login(client, username, password, chat, library)
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise Problem(explain_failure(exc)) from exc


def _login(client, username, password, chat, library=False):
    if library and chat:
        raise Problem("知识库只读连接不能授权对话执行。")
    # Only retry connection establishment. A read/write failure may follow a
    # successful login, and a failed subsequent GET must never replay credentials.
    for attempt in range(3):
        try:
            r = client.post(
                "/api/auth/sign-in/username",
                headers={"x-henubci-delegate": "create"} if chat else {},
                json={"username": username, "password": password, "rememberMe": False},
            )
            break
        except (httpx.ConnectError, httpx.ConnectTimeout):
            if attempt == 2:
                raise
            time.sleep(0.75 * (attempt + 1))
    if r.status_code == 429:
        raise Problem("登录尝试过于频繁，请稍后重试。")
    if r.status_code in (400,401,403):
        raise Problem("身份验证未通过，请在本机核对账号、密码和成员状态。")
    r.raise_for_status()
    if r.status_code != 200 or not client.cookies:
        raise Problem("登录失败，请检查账号、密码或服务状态。")
    if library:
        # This session has no need for the member directory or work history.
        data = client.get("/api/my/workbench", params={"section": "summary"}).raise_for_status().json()["data"]
        if type(data.get("memberId")) is not int or data["memberId"] <= 0:
            raise Problem("站点未提供本人编号，请核对网站版本。")
        queries = Queries(client, data["memberId"])
        queries.library_read = True
        return queries
    data = client.get("/api/students").raise_for_status().json()["data"]
    members = [m for m in data if (m.get("studentNo") or "").casefold() == username.casefold()]
    if len(members) != 1 or int(members[0]["id"]) <= 0:
        raise Problem("无法确认本人身份。")
    member = members[0]
    queries = Queries(
        client, member["id"], member.get("name"), root=Path(__file__).resolve().parent / "private"
    )
    # The all scope is restricted to the owner on the backend.
    if chat:
        grant = r.headers.get("x-henubci-chat-grant", "")
        if re.fullmatch(r"\d{13}\.[0-9a-f]{64}", grant):
            queries.chat_grant = grant
            queries.chat_tickets = {}
    queries.list_work_records()
    return queries


def _dispatch_request(queries, req):
    channel = req.get("chatClient")
    if isinstance(channel, str) and re.fullmatch("[0-9a-f]{32}", channel) and getattr(queries, "chat_grant", None):
        # Per-request context. The shared proof cache stays in this login process.
        queries = copy(queries)
        queries.chat_client = channel
    return dispatch(queries, req["name"], req["args"])


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(20)
        raw = self.rfile.readline(256 * 1024 + 1)
        if not raw:
            return
        if not raw.endswith(b"\n") or len(raw)>256*1024:
            self.wfile.write(b'{"error":"Request too large"}\n')
            return
        req = json.loads(raw)
        result = _dispatch_request(self.server.queries, req)
        self.wfile.write(json.dumps(result, ensure_ascii=False).encode() + b"\n")


_UnixServerBase = getattr(socketserver, "UnixStreamServer", socketserver.TCPServer)


class Local(_UnixServerBase):
    def clean_previews(self, logout=False):
        queries = getattr(self, "queries", None)
        if queries and queries.files:
            try:
                queries.files.cleanup(logout=logout)
            except (OSError, Problem):
                print("临时预览清理失败，请检查 private/previews 目录。", file=sys.stderr)

    def service_actions(self):
        self.clean_previews()

    def server_close(self):
        self.clean_previews(logout=True)
        super().server_close()

    def handle_error(self, request, client_address):
        print("本地请求未完成。", file=sys.stderr)


def prepare_terminal():
    os.chdir(Path(__file__).resolve().parent)
    if os.name != "nt":
        os.umask(0o077)
    warnings.simplefilter("error", getpass.GetPassWarning)
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise Problem("请在交互式终端中运行。")
    if os.name != "nt" and stat.S_IMODE(os.stat(".").st_mode) & 0o077:
        raise Problem("请将本项目目录权限设为 700。")


def check_socket():
    path = Path(SOCK)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return "free"
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
        raise Problem("连接路径被其他文件占用，已保留原文件。")
    with socket.socket(socket.AF_UNIX) as probe:
        probe.settimeout(1)
        code = probe.connect_ex(SOCK)
    if code == 0:
        return "active"
    if code != errno.ECONNREFUSED:
        raise Problem("无法确认登录服务状态，请检查旧窗口。")
    # Caller holds the login lock. Never replace a socket that changed meanwhile.
    if not os.path.samestat(info, path.lstat()):
        raise Problem("连接状态已变化，请刷新。")
    path.rename(path.with_name(SOCK + ".stale-" + str(info.st_ino) + "-" + os.urandom(4).hex()))
    return "recovered"


@contextmanager
def exclusive_login():
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(".personal.lock", flags, 0o600), "r+") as lock:
        if not stat.S_ISREG(os.fstat(lock.fileno()).st_mode):
            raise Problem("登录锁路径异常。")
        if fcntl is not None:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Problem("已有登录窗口或正在登录，请回到原窗口。")
        else:
            try:
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise Problem("已有登录窗口或正在登录，请回到原窗口。")
        if preferred_transport() == "unix":
            state = check_socket()
            stale_hint = ".personal.sock.stale-*"
        else:
            try:
                state = probe_loopback(LOOPBACK_FILE)
            except OSError as exc:
                raise Problem(str(exc)) from exc
            stale_hint = f"{LOOPBACK_FILE}.stale-*"
        if state == "active":
            raise Problem("本目录已有登录进程。请使用原连接，或在原窗口按 Ctrl+C 正常退出。")
        if state == "recovered":
            print(f"上次退出残留的连接文件已移至本目录的 {stale_hint}。")
        yield


@contextmanager
def bridge(queries):
    if preferred_transport() != "unix":
        def clean_previews(logout=False):
            if queries and queries.files:
                try:
                    queries.files.cleanup(logout=logout)
                except (OSError, Problem):
                    print("临时预览清理失败，请检查 private/previews 目录。", file=sys.stderr)

        with loopback_bridge(
            lambda req: _dispatch_request(queries, req),
            token_file=LOOPBACK_FILE,
            on_cleanup=clean_previews,
        ) as server:
            server.queries = queries
            yield server
        return

    with Local(SOCK, Handler) as server:
        marker = Path(SOCK).lstat()
        server.queries = queries
        server.clean_previews(logout=True)
        worker = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.15}, daemon=True
        )
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()
            try:
                if os.path.samestat(marker, Path(SOCK).lstat()):
                    Path(SOCK).unlink()
            except FileNotFoundError:
                pass


@contextmanager
def session(*, tasks=True):
    with exclusive_login():
        origin = trusted_origin(
            os.environ.get("HENUBCI_ORIGIN") or input("可信的 HenuBCI 服务地址（https://域名）：")
        )
        print("仅限本人。即将连接 " + origin + "。查询结果会提供给连接本机的 AI 客户端。")
        print("仅在信任本机同一系统账户下的程序、且数据允许提供给所选模型时继续。")
        if tasks:
            print("默认 YES 登录后可查询和提交草稿，执行须本人独立确认。")
            print("可选 CHAT 授权 15 分钟。本机使用 chat 配置的 AI 可直接发布或拒绝本连接新建的任务和公告，可能通知成员。网站无法验证回复是否本人输入。退出登录即撤销。")
        print("输入 LIBRARY 仅授权个人和共享知识库查询，文档名称和相关原文会提供给 AI。")
        choice = input("输入 YES、LIBRARY 或 CHAT 登录，其他输入取消：" if tasks else "输入 YES 或 LIBRARY 登录，其他输入取消：").strip()
        chat = tasks and choice == "CHAT"
        if choice not in ("YES", "LIBRARY") and not chat:
            raise Problem("已取消登录。")
        username = input("本人学号：").strip()
        if not username or not username.isalnum():
            raise Problem("学号格式不正确。")
        with httpx.Client(
            base_url=origin,
            headers={"Origin": origin},
            timeout=10,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            try:
                queries = login(client, username, getpass.getpass("HenuBCI 密码（不回显）："),
                                chat=chat, library=choice == "LIBRARY")
                if chat and not getattr(queries, "chat_grant", None):
                    print("网站未开放对话执行。本次仅启用查询和草稿，执行仍需独立确认。")
                queries.task_proposals = tasks and choice != "LIBRARY"
                with bridge(queries) as server:
                    print("本人身份已核验，保持此窗口开启。按 Ctrl+C 关闭并退出本次登录。")
                    yield server
            finally:
                if client.cookies:
                    try:
                        client.post("/api/auth/sign-out", json={}).raise_for_status()
                    except httpx.HTTPError:
                        print("本机连接已关闭，未确认服务端退出。")
                    client.cookies.clear()


def main():
    prepare_terminal()
    # A local login now negotiates query and task-preview capabilities together.
    # Keep the parameter for callers that explicitly need an isolated read-only
    # session, while the user-facing login always uses the unified bridge.
    with session(tasks=True):
        threading.Event().wait()


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("已关闭。")
    except Problem as e:
        sys.exit(str(e))
    except OSError:
        sys.exit("无法启动本机连接，请检查是否已有窗口运行，或查看 README。")
    except Exception:
        sys.exit("连接失败，请检查服务及网络。未输出个人信息。")
