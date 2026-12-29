"""ASGI compatibility entry point for Claude and the multi-client gateway."""
import asyncio
import os
import re
from contextlib import suppress

import httpx
from starlette.requests import Request

from .claude_auth import Provider
from .oauth_routes import OAuthRoutes, stop
from .tool_catalog import TOOL_NAMES, ToolCatalog, build_tools as build_tools, record_call
from .upstream import SignedOut, Site

SAFE_HEADERS = frozenset({
    b"host", b"origin", b"content-type", b"content-length", b"accept", b"mcp-protocol-version",
})
SITE_ERRORS = (ValueError, KeyError, TypeError, httpx.HTTPError, TimeoutError)


async def serve_tools(req, receive, send, oauth, catalog):
    headers = req.headers
    general = catalog.choices is not None
    allowed = ([], [oauth.auth.origin]) if general else ([], [oauth.auth.origin], ["https://claude.ai"])
    if req.scope["query_string"] or headers.getlist("origin") not in allowed:
        return stop(403)
    grant = oauth.auth.access(req)
    if not grant:
        return oauth.challenge()
    read_only = general and "x-henubci-access" in headers
    if read_only and headers.getlist("x-henubci-access") != ["read"]:
        return stop(403)
    selected = catalog.select(grant, read_only=read_only)
    if not selected:
        return oauth.challenge()
    handler, effective = selected
    previews = not general or "tasks:prepare" in effective.scope.split()
    if req.method != "POST":
        return stop(405, Allow="POST")
    try:
        async with asyncio.timeout(9):
            member_id = await oauth.site.check(grant.cookie)
    except SignedOut:
        return oauth.signed_out(grant)
    except SITE_ERRORS:
        return stop(502)

    def valid():
        return oauth.auth.access(req) is grant

    if not valid():
        return oauth.challenge()

    async def call(action, *args):
        if not valid():
            raise ValueError("请重新连接")
        tool = args[0] if action == "business" else TOOL_NAMES.get(action)
        library = "knowledge:read" in effective.scope.split() and action == "business"
        try:
            async with asyncio.timeout(60 if library else 20):
                result = await oauth.site.execute(
                    effective, member_id, valid, action, args, general=general, previews=previews
                )
        except (SignedOut, *SITE_ERRORS):
            if general and valid():
                record_call(grant, tool)
            if library:
                raise ValueError("未能核实知识库结果，请检查文档权限或重新连接。") from None
            raise ValueError("操作未核实。请检查登录、姓名、任务内容与时间，或重试查询回执。") from None
        # Revocation can race a slow upstream query. Never return those data.
        if not valid():
            raise ValueError("授权已失效，请重新连接")
        if general:
            record_call(grant, tool, result)
        return result

    async def reply(message):
        if message["type"] == "http.response.start":
            message["headers"] = [(k, v) for k, v in message["headers"] if k.lower() != b"cache-control"]
            message["headers"].append((b"cache-control", b"private, no-store"))
        await send(message)

    safe = [p for p in req.scope["headers"] if p[0].lower() in SAFE_HEADERS]
    await handler({**req.scope, "headers": safe, "state": {"call": call}}, receive, reply)
    return None


def create(host, transport=None, *, provider=Provider):
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*(:[0-9]+)?", host):
        raise ValueError("Expected an HTTPS hostname")
    origin = "https://" + host
    auth = provider(origin)
    oauth = OAuthRoutes(auth, Site(origin, transport))
    catalog = ToolCatalog(host, oauth.resource, getattr(auth, "choices", None))
    slots = asyncio.Semaphore(8)

    async def gateway(scope, receive, send):
        if scope["type"] == "lifespan":
            job = asyncio.create_task(oauth.cleanup())
            try:
                return await catalog.lifespan(scope, receive, send)
            finally:
                job.cancel()
                if oauth.store:
                    oauth.store.close()
                with suppress(asyncio.CancelledError):
                    await job
        if scope["type"] != "http":
            return
        req = Request(scope, receive)
        if req.headers.getlist("host") != [host]:
            return await stop(403)(scope, receive, send)
        result = oauth.discovery(req)
        if result is not None:
            return await result(scope, receive, send)
        if slots.locked():
            return await stop(429)(scope, receive, send)
        async with slots:
            if req.url.path == oauth.resource:
                result = await serve_tools(req, receive, send, oauth, catalog)
            else:
                result = await oauth.handle(req)
            if result is not None:
                return await result(scope, receive, send)

    return gateway


def factory():
    return create(os.environ["PUBLIC_HOST"])
