"""Cross-platform loopback IPC transport (127.0.0.1 ephemeral port + 0o600 bearer token).

Designed as a secure Windows-ready fallback alongside Unix Domain Sockets in
``connect.py``. All credentials stay local to the current user session:
- Binds strictly to ``127.0.0.1`` on an OS-assigned ephemeral port (port 0).
- Generates a fresh 256-bit bearer token per session.
- Persists endpoint metadata atomically with ``0o600`` permissions (no symlinks).
- Verifies tokens in constant time via ``hmac.compare_digest``.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import errno
import hmac
import json
import os
from pathlib import Path
import secrets
import socket
import socketserver
import stat
import sys
import threading
from typing import Any, Callable

LOOPBACK_FILE = ".personal.ipc.json"
MAX_REQUEST_BYTES = 256 * 1024
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MIN_TOKEN_LEN = 32


@dataclass(frozen=True)
class LoopbackEndpoint:
    """Connection metadata for an active loopback IPC session."""

    host: str
    port: int
    token: str
    pid: int
    version: int = 1


def supports_unix_sockets() -> bool:
    """Return True when the current platform supports AF_UNIX stream servers."""
    return (
        os.name != "nt"
        and hasattr(socket, "AF_UNIX")
        and hasattr(socketserver, "UnixStreamServer")
    )


def preferred_transport() -> str:
    """Select IPC transport: preserve Unix sockets on POSIX unless overridden."""
    override = os.environ.get("HENUBCI_IPC_TRANSPORT", "").strip().lower()
    if override in ("loopback", "tcp"):
        return "loopback"
    if override == "unix" and supports_unix_sockets():
        return "unix"
    return "unix" if supports_unix_sockets() else "loopback"


def generate_token() -> str:
    """Generate a high-entropy per-session bearer token (256 bits)."""
    return secrets.token_urlsafe(32)


def verify_token(provided: Any, expected: str) -> bool:
    """Constant-time bearer token verification."""
    if not isinstance(provided, str) or not isinstance(expected, str):
        return False
    if len(expected) < MIN_TOKEN_LEN or not provided:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def _validate_endpoint_data(data: Any) -> LoopbackEndpoint:
    if not isinstance(data, dict):
        raise ValueError("Invalid IPC endpoint payload.")
    host = data.get("host")
    port = data.get("port")
    token = data.get("token")
    pid = data.get("pid", 0)
    version = data.get("version", 1)
    if host != "127.0.0.1":
        raise ValueError("IPC endpoint must bind strictly to 127.0.0.1.")
    if type(port) is not int or not (1 <= port <= 65535):
        raise ValueError("Invalid IPC port.")
    if not isinstance(token, str) or len(token) < MIN_TOKEN_LEN:
        raise ValueError("Invalid IPC bearer token.")
    if type(pid) is not int or pid < 0:
        raise ValueError("Invalid IPC process id.")
    if version != 1:
        raise ValueError("Unsupported IPC endpoint version.")
    return LoopbackEndpoint(host=host, port=port, token=token, pid=pid, version=version)


def write_endpoint(path: str | Path, endpoint: LoopbackEndpoint) -> os.stat_result:
    """Atomically write endpoint metadata with 0o600 permissions, refusing symlinks."""
    target = Path(path)
    try:
        existing = target.lstat()
    except FileNotFoundError:
        existing = None
    if existing is not None and not stat.S_ISREG(existing.st_mode):
        raise OSError("Refusing to overwrite non-regular IPC endpoint path.")

    payload = json.dumps(
        {
            "version": endpoint.version,
            "host": endpoint.host,
            "port": endpoint.port,
            "token": endpoint.token,
            "pid": endpoint.pid,
        },
        ensure_ascii=False,
    ).encode("utf-8") + b"\n"

    tmp_name = f".{target.name}.tmp-{os.getpid()}-{secrets.token_hex(6)}"
    tmp_path = target.with_name(tmp_name)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(tmp_path, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt":
            os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise
    return target.lstat()


def load_endpoint(path: str | Path) -> LoopbackEndpoint:
    """Load and validate an IPC endpoint file, checking file type and permissions."""
    target = Path(path)
    info = target.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise PermissionError("IPC endpoint file must be a regular file.")
    if os.name != "nt":
        if info.st_uid != os.getuid():
            raise PermissionError("IPC endpoint file is not owned by the current user.")
        if stat.S_IMODE(info.st_mode) & 0o077:
            raise PermissionError("IPC endpoint file permissions are too permissive.")
    raw = target.read_bytes()
    if len(raw) > 8192:
        raise ValueError("IPC endpoint file is too large.")
    return _validate_endpoint_data(json.loads(raw.decode("utf-8")))


def probe_loopback(path: str | Path = LOOPBACK_FILE) -> str:
    """Check whether an existing loopback endpoint file is free, active, or recovered."""
    target = Path(path)
    try:
        info = target.lstat()
    except FileNotFoundError:
        return "free"
    if not stat.S_ISREG(info.st_mode):
        raise OSError("连接路径被非普通文件占用，已保留原文件。")
    if os.name != "nt" and info.st_uid != os.getuid():
        raise OSError("连接路径被其他用户文件占用，已保留原文件。")
    try:
        ep = load_endpoint(target)
    except (OSError, ValueError):
        ep = None
    if ep is not None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(1)
            code = probe.connect_ex((ep.host, ep.port))
        if code == 0:
            return "active"
        if code not in (errno.ECONNREFUSED, getattr(errno, "WSAECONNREFUSED", 10061)):
            raise OSError("无法确认登录服务状态，请检查旧窗口。")
    if not os.path.samestat(info, target.lstat()):
        raise OSError("连接状态已变化，请刷新。")
    stale = target.with_name(f"{target.name}.stale-{info.st_ino}-{secrets.token_hex(4)}")
    target.rename(stale)
    return "recovered"


class LoopbackRequestHandler(socketserver.StreamRequestHandler):
    """Line-delimited JSON request handler protected by a per-session bearer token."""

    def handle(self) -> None:
        self.connection.settimeout(20)
        raw = self.rfile.readline(MAX_REQUEST_BYTES + 1)
        if not raw:
            return
        if not raw.endswith(b"\n") or len(raw) > MAX_REQUEST_BYTES:
            self._write_json({"error": "Request too large"})
            return
        try:
            req = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self._write_json({"error": "Invalid request"})
            return
        if not isinstance(req, dict):
            self._write_json({"error": "Invalid request"})
            return
        if not verify_token(req.get("token"), self.server.token):
            self._write_json({"error": "Unauthorized"})
            return
        payload = {k: v for k, v in req.items() if k != "token"}
        try:
            result = self.server.handle_payload(payload)
        except Exception:
            self._write_json({"error": "Internal bridge error"})
            return
        self._write_json(result)

    def _write_json(self, obj: Any) -> None:
        self.wfile.write(json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n")


class LoopbackIPCServer(socketserver.ThreadingTCPServer):
    """Single-user loopback TCP server bound strictly to 127.0.0.1:0."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        handle_payload: Callable[[dict[str, Any]], Any],
        *,
        token: str | None = None,
        on_cleanup: Callable[[bool], None] | None = None,
    ) -> None:
        self.handle_payload = handle_payload
        self.token = token or generate_token()
        if len(self.token) < MIN_TOKEN_LEN:
            raise ValueError("Bearer token entropy is too low.")
        self._on_cleanup = on_cleanup
        super().__init__(("127.0.0.1", 0), LoopbackRequestHandler)

    @property
    def endpoint(self) -> LoopbackEndpoint:
        host, port = self.server_address[:2]
        return LoopbackEndpoint(host=str(host), port=int(port), token=self.token, pid=os.getpid())

    def service_actions(self) -> None:
        if self._on_cleanup is not None:
            self._on_cleanup(False)

    def server_close(self) -> None:
        if self._on_cleanup is not None:
            self._on_cleanup(True)
        super().server_close()

    def handle_error(self, request: Any, client_address: Any) -> None:
        print("本地回环请求未完成。", file=sys.stderr)


@contextmanager
def loopback_bridge(
    handle_payload: Callable[[dict[str, Any]], Any],
    *,
    token_file: str | Path = LOOPBACK_FILE,
    on_cleanup: Callable[[bool], None] | None = None,
):
    """Run a loopback IPC server and manage its 0o600 bearer token file."""
    target = Path(token_file)
    with LoopbackIPCServer(handle_payload, on_cleanup=on_cleanup) as server:
        marker = write_endpoint(target, server.endpoint)
        if on_cleanup is not None:
            on_cleanup(True)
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
                if os.path.samestat(marker, target.lstat()):
                    target.unlink()
            except FileNotFoundError:
                pass


def call_loopback(
    name: str,
    args: dict[str, Any],
    *,
    token_file: str | Path = LOOPBACK_FILE,
    timeout: float = 28.0,
    chat_client: str | None = None,
    endpoint: LoopbackEndpoint | None = None,
    token_override: str | None = None,
) -> dict[str, Any]:
    """Send a single authenticated JSON request over the loopback IPC transport."""
    ep = endpoint or load_endpoint(token_file)
    packet: dict[str, Any] = {
        "token": ep.token if token_override is None else token_override,
        "name": name,
        "args": args,
    }
    if chat_client:
        packet["chatClient"] = chat_client
    with socket.create_connection((ep.host, ep.port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(json.dumps(packet, default=str, ensure_ascii=False).encode("utf-8") + b"\n")
        with sock.makefile("rb") as reader:
            raw = reader.readline(MAX_RESPONSE_BYTES)
            if not raw:
                raise OSError("Empty response from loopback IPC server.")
            return json.loads(raw.decode("utf-8"))
