"""Unit tests for cross-platform loopback IPC and gateway /healthz endpoint."""

from __future__ import annotations

import errno
import io
import json
import os
from pathlib import Path
import socket
import stat
import tempfile
import unittest
from unittest.mock import patch

from starlette.testclient import TestClient

from henubci_mcp.runtime.ipc import (
    LOOPBACK_FILE,
    LoopbackEndpoint,
    LoopbackRequestHandler,
    call_loopback,
    generate_token,
    load_endpoint,
    loopback_bridge,
    preferred_transport,
    probe_loopback,
    supports_unix_sockets,
    verify_token,
    write_endpoint,
)
from mobile.gateway import HEALTHZ, health_payload, with_healthz


def _can_bind_loopback() -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return True
    except OSError as exc:
        if exc.errno in (errno.EPERM, errno.EACCES):
            return False
        raise


class _FakeConn:
    def __init__(self) -> None:
        self.timeout: float | None = None

    def settimeout(self, value: float) -> None:
        self.timeout = value


class _FakeServer:
    def __init__(self, token: str, handle_payload) -> None:
        self.token = token
        self.handle_payload = handle_payload


def _invoke_handler(raw_bytes: bytes, token: str, handle_payload) -> dict:
    """Invoke LoopbackRequestHandler directly on in-memory streams (works even without socket bind)."""
    handler = LoopbackRequestHandler.__new__(LoopbackRequestHandler)
    handler.connection = _FakeConn()
    handler.rfile = io.BytesIO(raw_bytes)
    handler.wfile = io.BytesIO()
    handler.server = _FakeServer(token, handle_payload)
    handler.handle()
    out = handler.wfile.getvalue()
    return json.loads(out.decode("utf-8")) if out else {}


class TestLoopbackIPC(unittest.TestCase):
    def test_verify_token_accepts_exact_and_rejects_invalid(self):
        token = generate_token()
        self.assertGreaterEqual(len(token), 32)
        self.assertTrue(verify_token(token, token))
        self.assertFalse(verify_token(token + "x", token))
        self.assertFalse(verify_token("", token))
        self.assertFalse(verify_token(None, token))
        self.assertFalse(verify_token(12345, token))
        self.assertFalse(verify_token("short", "short"))

    def test_write_and_load_endpoint_permissions_and_validation(self):
        token = generate_token()
        ep = LoopbackEndpoint(host="127.0.0.1", port=45123, token=token, pid=os.getpid())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / LOOPBACK_FILE
            write_endpoint(path, ep)
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(path.lstat().st_mode), 0o600)
            loaded = load_endpoint(path)
            self.assertEqual(loaded, ep)

            if os.name != "nt":
                os.chmod(path, 0o644)
                with self.assertRaises(PermissionError):
                    load_endpoint(path)
                os.chmod(path, 0o600)

                link = Path(tmp) / "link.json"
                os.symlink(path, link)
                with self.assertRaises(PermissionError):
                    load_endpoint(link)
                with self.assertRaises(OSError):
                    write_endpoint(link, ep)

            bad_host = Path(tmp) / "bad_host.json"
            bad_host.write_text(
                json.dumps({"version": 1, "host": "0.0.0.0", "port": 12345, "token": token, "pid": 1}),
                encoding="utf-8",
            )
            if os.name != "nt":
                os.chmod(bad_host, 0o600)
            with self.assertRaises(ValueError):
                load_endpoint(bad_host)

    def test_handler_in_memory_token_validation_and_roundtrip(self):
        token = generate_token()
        seen = []

        def handle_payload(req: dict):
            seen.append(req)
            return {"ok": True, "echo": req}

        valid_raw = json.dumps({"token": token, "name": "ping", "args": {"x": 1}}).encode() + b"\n"
        reply = _invoke_handler(valid_raw, token, handle_payload)
        self.assertEqual(reply, {"ok": True, "echo": {"name": "ping", "args": {"x": 1}}})
        self.assertNotIn("token", seen[0])

        wrong_raw = json.dumps({"token": generate_token(), "name": "ping", "args": {}}).encode() + b"\n"
        self.assertEqual(_invoke_handler(wrong_raw, token, handle_payload), {"error": "Unauthorized"})

        missing_raw = json.dumps({"name": "ping", "args": {}}).encode() + b"\n"
        self.assertEqual(_invoke_handler(missing_raw, token, handle_payload), {"error": "Unauthorized"})
        self.assertEqual(len(seen), 1)

        malformed = b"not-json\n"
        self.assertEqual(_invoke_handler(malformed, token, handle_payload), {"error": "Invalid request"})

    def test_loopback_roundtrip_and_wrong_token_rejection(self):
        if not _can_bind_loopback():
            self.skipTest("Loopback bind is blocked in this sandbox environment.")

        seen = []

        def handle_payload(req: dict):
            seen.append(req)
            return {"data": {"tool": req["name"], "args": req["args"]}}

        with tempfile.TemporaryDirectory() as tmp:
            token_path = Path(tmp) / LOOPBACK_FILE
            with loopback_bridge(handle_payload, token_file=token_path) as server:
                self.assertTrue(token_path.exists())
                if os.name != "nt":
                    self.assertEqual(stat.S_IMODE(token_path.lstat().st_mode), 0o600)
                self.assertEqual(server.endpoint.host, "127.0.0.1")
                self.assertGreater(server.endpoint.port, 0)
                self.assertEqual(probe_loopback(token_path), "active")

                ok = call_loopback("get_my_dashboard", {"day": "today"}, token_file=token_path)
                self.assertEqual(ok, {"data": {"tool": "get_my_dashboard", "args": {"day": "today"}}})
                self.assertNotIn("token", seen[-1])

                rejected = call_loopback(
                    "get_my_dashboard",
                    {},
                    token_file=token_path,
                    token_override=generate_token(),
                )
                self.assertEqual(rejected, {"error": "Unauthorized"})
                self.assertEqual(len(seen), 1)

                empty_tok = call_loopback(
                    "get_my_dashboard",
                    {},
                    token_file=token_path,
                    token_override="",
                )
                self.assertEqual(empty_tok, {"error": "Unauthorized"})
                self.assertEqual(len(seen), 1)

            self.assertFalse(token_path.exists())
            self.assertEqual(probe_loopback(token_path), "free")

    def test_transport_selection_preserves_posix_unix_default(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HENUBCI_IPC_TRANSPORT", None)
            if supports_unix_sockets():
                self.assertEqual(preferred_transport(), "unix")
            else:
                self.assertEqual(preferred_transport(), "loopback")

        with patch.dict(os.environ, {"HENUBCI_IPC_TRANSPORT": "loopback"}):
            self.assertEqual(preferred_transport(), "loopback")

        import connect
        self.assertEqual(connect.SOCK, ".personal.sock")


class TestGatewayHealthz(unittest.TestCase):
    def test_healthz_endpoint_and_passthrough(self):
        async def inner(scope, receive, send):
            if scope["type"] == "lifespan":
                while True:
                    msg = await receive()
                    if msg["type"] == "lifespan.startup":
                        await send({"type": "lifespan.startup.complete"})
                    elif msg["type"] == "lifespan.shutdown":
                        await send({"type": "lifespan.shutdown.complete"})
                        return
            await send({"type": "http.response.start", "status": 404, "headers": []})
            await send({"type": "http.response.body", "body": b"not-found"})

        wrapped = with_healthz(inner, drafts=False)
        with TestClient(wrapped) as client:
            res = client.get(HEALTHZ)
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json(), health_payload(drafts=False))
            self.assertIn("no-store", res.headers.get("cache-control", ""))

            head = client.head(HEALTHZ)
            self.assertEqual(head.status_code, 200)

            post = client.post(HEALTHZ)
            self.assertEqual(post.status_code, 405)
            self.assertEqual(post.headers.get("allow"), "GET, HEAD")

            other = client.get("/connect/other")
            self.assertEqual(other.status_code, 404)


if __name__ == "__main__":
    unittest.main()
