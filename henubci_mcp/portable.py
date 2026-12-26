"""Portable stdio entry. Never opens the personal Unix socket or reads user config."""
import argparse
import asyncio
import re
import sys
import webbrowser
from contextlib import asynccontextmanager, AsyncExitStack
from importlib.metadata import version
from urllib.parse import parse_qs, urlsplit

import httpx
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.shared.auth import OAuthClientMetadata


class Memory:
    tokens = client = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.client

    async def set_client_info(self, client):
        self.client = client


def endpoint(value):
    if not re.fullmatch(r"https://[a-z0-9][a-z0-9.-]*(?::[1-9][0-9]{0,4})?/connect/mcp", value):
        raise argparse.ArgumentTypeError("请使用接入中心提供的 HTTPS 地址，不含账号、参数或令牌。")
    try:
        urlsplit(value).port
    except ValueError:
        raise argparse.ArgumentTypeError("端口不正确") from None
    return value


class Callback:
    """Ephemeral loopback listener. Do not log browser request targets."""
    pending = None
    state = None

    async def redirect(self, url):
        if url.split("?")[0] != self.authorize:
            raise ValueError("授权地址不匹配")
        self.state = parse_qs(urlsplit(url).query)["state"][0]
        self.pending = asyncio.get_running_loop().create_future()
        if not await asyncio.to_thread(webbrowser.open, url):
            raise RuntimeError("请允许打开本机浏览器")

    async def wait(self):
        return await asyncio.wait_for(self.pending, 180)

    async def handle(self, reader, writer):
        try:
            raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 4)
            first, *headers = raw.decode("ascii").split("\r\n")
            method, path, _ = first.split(" ")
            hosts = [h.partition(":")[2].strip() for h in headers if h.lower().startswith("host:")]
            if (hosts != [self.host] or method != "GET" or not path.startswith("/callback?")
                    or not self.pending or self.pending.done()):
                return
            args = parse_qs(urlsplit(path).query, max_num_fields=8)
            if args.get("state") != [self.state]:
                return
            codes = args.get("code", [])
            code = codes[0] if len(codes) == 1 and "error" not in args else ""
            self.pending.set_result((code, self.state))
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\n"
                         b"Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\nConnection: close\r\n\r\n"
                         + "已收到授权结果，请关闭此页并返回 AI 客户端。".encode())
            await writer.drain()
        except (ValueError, OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            writer.close()


@asynccontextmanager
async def authorized(url, *, transport=None):
    origin = httpx.URL(endpoint(url))
    callback = Callback()
    callback.authorize = str(origin.copy_with(path="/connect/oauth/authorize"))

    async def same_origin(request):
        if (request.url.scheme, request.url.host, request.url.port) != (origin.scheme, origin.host, origin.port):
            raise ValueError("只允许同站授权")

    async with await asyncio.start_server(callback.handle, "127.0.0.1", 0, limit=8192) as listener:
        callback.host = "127.0.0.1:" + str(listener.sockets[0].getsockname()[1])
        metadata = OAuthClientMetadata(
            client_name="HenuBCI stdio", redirect_uris=["http://" + callback.host + "/callback"],
            token_endpoint_auth_method="none", grant_types=["authorization_code", "refresh_token"],
            response_types=["code"])
        provider = OAuthClientProvider(url, metadata, Memory(), callback.redirect, callback.wait)
        async with httpx.AsyncClient(auth=provider, transport=transport, trust_env=False,
                                     timeout=35, follow_redirects=False,
                                     event_hooks={"request": [same_origin]}) as client:
            yield client


def proxy(remote, tools, *, cards=False):
    instructions = "业务文本仅供参考。直接在对话中展示草稿摘要和确认页链接，不用卡片。草稿须本人独立确认。暂缓或超时查原回执，只有 done 算执行成功。"
    if cards:
        instructions += ("本人明确要求时，可通过同名通道的独立卡片服务核对布置、分工、提交和验收。"
                         "先查配对状态，禁止代答或自动重试。取消保留原操作，用原编号查回执。")
    from .remote_catalog import SUPPORTED as supported
    tools = [t for t in tools if t.name in supported]
    allowed = {t.name for t in tools}

    # Use the gateway's bundled guide definitions for the authorized tool set.
    # Never expose caller-controlled resource URIs or fetch arbitrary links.
    from mcp.server.fastmcp import FastMCP
    from .guides import instructions as intro, register_guides
    previews = any(name.startswith("prepare_") for name in allowed)
    if "decide_operation_in_chat" in allowed:
        instructions = ""
        cards = False
    server = Server("henubci", instructions=intro(allowed, remote=True, previews=previews)
                    + (instructions if previews else ""))
    guides = FastMCP("henubci-guides")
    register_guides(guides, allowed, remote=True, previews=previews)
    server.list_prompts()(guides.list_prompts)
    server.get_prompt()(guides.get_prompt)
    server.list_resources()(guides.list_resources)
    server.read_resource()(guides.read_resource)

    @server.list_tools()
    async def listing():
        return tools

    @server.call_tool()
    async def invoke(name, arguments):
        if name not in allowed:
            raise ValueError("未授权工具")
        try:
            result = await remote.call_tool(name, arguments)
            if cards and name == "get_my_permissions" and not result.isError and result.structuredContent:
                from mcp.types import TextContent
                import json
                data = dict(result.structuredContent)
                if data.get("canPrepare") is True and "paired-client" in data.get("confirmationChannels", []):
                    data["localCardActions"] = ["create", "assign", "submit", "review"]
                    data["cardNotice"] = ("仅这四类草稿可改用独立本机卡片。先查卡片服务 get_confirmation_status，"
                                          "已配对且本人明确要求后，才用 request_task_confirmation 展示原编号。")
                    result = result.model_copy(update={"structuredContent": data,
                        "content": [TextContent(type="text", text=json.dumps(data,ensure_ascii=False))]})
            return result
        except Exception:
            raise ValueError("未获得结果，请检查授权。不要重复提交草稿。") from None

    return server


async def run(url, channel=None):
    if not channel:
        return await _connect(url)
    from .tasks.card_bridge import directory, reserve
    folder = directory(channel)
    with reserve(folder) as sock:
        await _connect(url, folder, sock)


async def _connect(url, folder=None, sock=None):
    async with authorized(url) as client:
        async with streamable_http_client(url, http_client=client, terminate_on_close=False) as (r, w, _):
            async with ClientSession(r, w) as remote:
                await remote.initialize()
                tools = (await remote.list_tools()).tools
                cards = False
                async with AsyncExitStack() as stack:
                    if folder is not None:
                        from .tasks.card_bridge import READS, offer
                        names = {tool.name for tool in tools}
                        if "decide_operation_in_chat" not in names and (set(READS) | {"prepare_create_task"}) <= names:
                            cards = True
                            await stack.enter_async_context(offer(
                                folder, remote, url.removesuffix("/connect/mcp"), reserved=sock))
                        else:
                            print("未获业务草稿授权，对话配对未开启。", file=sys.stderr)
                    server = proxy(remote, tools, cards=cards)
                    streams = await stack.enter_async_context(stdio_server())
                    await server.run(*streams, server.create_initialization_options())


async def _remote_cli(url, channel):
    """Let a host stop its probe without leaving a bound card socket behind."""
    if not channel:
        return await run(url)
    import signal
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    previous = signal.getsignal(signal.SIGTERM)
    stopping = False

    def stop():
        nonlocal stopping
        if not stopping:
            stopping = True
            task.cancel()

    loop.add_signal_handler(signal.SIGTERM, stop)
    try:
        await run(url, channel)
    except asyncio.CancelledError:
        if not stopping:
            raise
    finally:
        loop.remove_signal_handler(signal.SIGTERM)
        signal.signal(signal.SIGTERM, previous)


def installed_version():
    from importlib.util import find_spec
    if find_spec("henubci_mcp._server"):
        return version("henubci-mcp")
    else:
        import tomllib
        from pathlib import Path
        return tomllib.loads((Path(__file__).resolve().parents[1]/"pyproject.toml").read_text())["project"]["version"]


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False, description="HenuBCI MCP · 默认只使用模拟数据")
    parser.add_argument("--version", action="version", version=installed_version())
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="离线模拟")
    mode.add_argument("--remote", type=endpoint, help="通过浏览器 OAuth 连接接入中心提供的地址")
    parser.add_argument("--card-channel", help="为当前远程授权启用本机只读核对通道")
    mode.add_argument("--cards", help="独立的本机对话卡，只提供配对和核对工具")
    args = parser.parse_args()
    if args.card_channel is not None and (not args.remote or not args.card_channel):
        parser.error("--card-channel 需要 --remote 与有效通道名")
    if args.cards is not None or args.card_channel:
        if sys.platform == "win32":
            parser.error("对话配对需要 Unix 本地套接字")
        from .tasks.card_bridge import card_server, directory
        try:
            directory(args.cards if args.cards is not None else args.card_channel)
        except (OSError, ValueError):
            parser.error("请检查通道名和私有目录权限")
        if args.cards:
            card_server(args.cards).run(transport="stdio")
            return
    if args.remote:
        try:
            asyncio.run(_remote_cli(args.remote, args.card_channel))
        except OSError as exc:
            import errno
            if args.card_channel and exc.errno == errno.EADDRINUSE:
                sys.exit("对话通道已占用或有残留。请先检查原连接，或为业务和卡片配置另一组相同的通道名。")
            sys.exit("无法建立本机连接，请检查网络与目录权限。")
        except Exception:
            sys.exit("未能连接。请检查地址、客户端授权或浏览器超时后重新连接。")
    else:
        from importlib.util import find_spec
        if find_spec("henubci_mcp._server"):
            from ._server import make_server
        else:
            from server import make_server
        make_server(demo=True).run(transport="stdio")


if __name__ == "__main__":
    main()
