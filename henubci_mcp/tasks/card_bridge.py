"""A local read-only link to one live OAuth grant. No ticket or decision RPC."""
import asyncio
from contextlib import asynccontextmanager, contextmanager, nullcontext
import json
import os
from pathlib import Path
import re
import socket
import stat

from .approval import UUID

READS = ("get_my_permissions", "get_operation_preview", "get_operation_status")
CARDS = ("get_confirmation_status", "pair_confirmation_client",
         "request_task_confirmation", "disconnect_confirmation_client")
LIMIT = 512 * 1024


def directory(channel):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,23}", channel):
        raise ValueError("通道名称无效")
    parent = Path.home() / ".henubci-cards"
    folder = parent / channel
    for item in (parent, folder):
        item.mkdir(mode=0o700, exist_ok=True)
        info = item.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("通道目录必须为本人私有目录")
    return folder


def validate(name, args):
    if name not in READS or type(args) is not dict:
        raise ValueError()
    if name == READS[0]:
        if args:
            raise ValueError()
    elif set(args) != {"operation_id"} or not UUID.fullmatch(args["operation_id"]):
        raise ValueError()


@contextmanager
def reserve(folder):
    """Claim the channel before OAuth. Do not listen until the grant is checked."""
    path = folder / "source.sock"
    with socket.socket(socket.AF_UNIX) as sock:
        sock.bind(str(path))
        marker = path.lstat()
        try:
            os.chmod(path, 0o600)
            yield sock
        finally:
            try:
                if os.path.samestat(marker, path.lstat()):
                    path.unlink()
            except FileNotFoundError:
                pass


@asynccontextmanager
async def offer(folder, remote, origin, *, reserved=None):
    """Pin one verifier connection to the current running bridge. No reconnect."""
    clients = set()

    async def check(reader, writer):
        try:
            if clients:
                return
            clients.add(writer)
            while line := await reader.readline():
                name, args = json.loads(line)
                validate(name, args)
                result = await asyncio.wait_for(remote.call_tool(name, args), 20)
                data = result.structuredContent
                if result.isError or type(data) is not dict or 'ticket' in data:
                    break
                if name == READS[0]:
                    if data.get('approvalOrigin') != origin or data.get('canPrepare') is not True:
                        break
                else:
                    if data.get("operationId") != args["operation_id"]:
                        break
                    data = {k:v for k,v in data.items()
                            if k in ("operationId","state","result","action","expiresAt","preview")}
                raw = json.dumps(data, ensure_ascii=False).encode()
                if len(raw) >= LIMIT:
                    break
                writer.write(raw + b"\n")
                await writer.drain()
        except (Exception, asyncio.CancelledError):
            pass  # Never send raw RPC errors or credentials to a local peer.
        finally:
            clients.discard(writer)
            writer.close()

    # Passing a bound socket avoids asyncio unlinking someone else's path.
    with reserve(folder) if reserved is None else nullcontext(reserved) as sock:
        try:
            async with await asyncio.start_unix_server(check, sock=sock, limit=512):
                yield
        finally:
            for writer in tuple(clients):
                writer.close()


class Source:
    """Synchronous verifier used only by the independently signed-in desktop."""
    def __init__(self, folder):
        path = folder / "source.sock"
        info = path.lstat()
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError()
        self.socket = socket.socket(socket.AF_UNIX)
        try:
            self.socket.settimeout(25)
            self.socket.connect(str(path))
            self.stream = self.socket.makefile("rb")
        except BaseException:
            self.socket.close()
            raise

    def close(self):
        self.stream.close()
        self.socket.close()

    def __call__(self, name, args):
        validate(name, args)
        self.socket.sendall(json.dumps([name, args]).encode()+b"\n")
        line = self.stream.readline(LIMIT)
        if not line.endswith(b"\n"):
            raise ValueError("原授权不可用")
        return {"data":json.loads(line)}


def card_server(channel):
    from mcp.server.fastmcp import FastMCP
    from .interactive import register_interactive
    class CardServer(FastMCP):
        async def list_tools(self):
            tools = await super().list_tools()
            for tool in tools:
                tool.inputSchema["additionalProperties"] = False
            return tools

        async def call_tool(self, name, arguments):
            fields = {"operation_id"} if name == "request_task_confirmation" else set()
            if name not in CARDS or not isinstance(arguments, dict) or set(arguments) != fields:
                raise ValueError("本机卡片不接受决定或额外字段。")
            if fields and (type(arguments["operation_id"]) is not str
                           or not UUID.fullmatch(arguments["operation_id"])):
                raise ValueError("请使用原始操作编号。")
            return await super().call_tool(name, arguments)

    server = CardServer("henubci_cards", instructions=(
        "仅在本人明确要求时使用。先查表单支持。配对后核对原编号，"
        "本人决定，禁止代答、自动重试或重建草稿。到原业务服务查回执。"))
    register_interactive(server, None, CARDS, pair_path=str(directory(channel)/"pair.sock"))
    return server
