"""Interactive single-account bridge. Run separately, never as a model tool."""

from contextlib import contextmanager
import errno
import fcntl
import socket
import threading
import getpass
import warnings
import json
import os
import re
from pathlib import Path
import socketserver
import stat
import sys
import httpx
from service import Queries, Problem, dispatch

SOCK = ".personal.sock"


def trusted_origin(value):
    """Only accept a bare HTTPS origin from the local operator."""
    value = value.strip().rstrip("/")
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", value):
        raise Problem("请输入可信的 HTTPS 服务地址，不含路径、账号或查询参数。")
    return value


def login(client, username, password):
    r = client.post(
        "/api/auth/sign-in/username",
        json={"username": username, "password": password, "rememberMe": False},
    )
    if r.status_code == 429:
        raise Problem("登录尝试过于频繁，请稍后重试。")
    if r.status_code != 200 or not client.cookies:
        raise Problem("登录失败，请检查账号、密码或服务状态。")
    data = client.get("/api/students").raise_for_status().json()["data"]
    members = [m for m in data if (m.get("studentNo") or "").casefold() == username.casefold()]
    if len(members) != 1 or int(members[0]["id"]) <= 0:
        raise Problem("无法确认本人身份。")
    member = members[0]
    queries = Queries(
        client, member["id"], member.get("name"), root=Path(__file__).resolve().parent / "private"
    )
    # The all scope is restricted to the owner on the backend.
    queries.list_work_records()
    return queries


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
        result = dispatch(self.server.queries, req["name"], req["args"])
        self.wfile.write(json.dumps(result, ensure_ascii=False).encode() + b"\n")


class Local(socketserver.UnixStreamServer):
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
    os.umask(0o077)
    warnings.simplefilter("error", getpass.GetPassWarning)
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise Problem("请在交互式终端中运行。")
    if stat.S_IMODE(os.stat(".").st_mode) & 0o077:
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
    with os.fdopen(
        os.open(".personal.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+"
    ) as lock:
        if not stat.S_ISREG(os.fstat(lock.fileno()).st_mode):
            raise Problem("登录锁路径异常。")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Problem("已有登录窗口或正在登录，请回到原窗口。")
        state = check_socket()
        if state == "active":
            raise Problem("本目录已有登录进程。请使用原连接，或在原窗口按 Ctrl+C 正常退出。")
        if state == "recovered":
            print("上次退出残留的连接文件已移至本目录的 .personal.sock.stale-*。")
        yield


@contextmanager
def bridge(queries):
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
def session(*, tasks=False):
    with exclusive_login():
        origin = trusted_origin(
            os.environ.get("HENUBCI_ORIGIN") or input("可信的 HenuBCI 服务地址（https://域名）：")
        )
        print("仅限本人。即将连接 " + origin + "。查询结果会提供给连接本机的 AI 客户端。")
        print("仅在信任本机同一系统账户下的程序、且数据允许提供给所选模型时继续。")
        if tasks:
            print("本次允许 AI 和终端向网站发送任务草稿，网站不会自动执行。仅本人通过独立浏览器确认后执行。")
        if input("输入 YES 同意登录，其他输入取消：").strip() != "YES":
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
                queries = login(client, username, getpass.getpass("HenuBCI 密码（不回显）："))
                queries.task_proposals = tasks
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
    with session(tasks=sys.argv[1:]==["--tasks"]):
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
