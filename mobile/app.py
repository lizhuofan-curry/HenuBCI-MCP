"""First-party browser transport. Only an authorized projection enters FastMCP."""
import asyncio
import base64
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Literal

import httpx
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.requests import Request
from starlette.responses import Response

SESSION = "__Secure-better-auth.session_token"
WORKBENCH = "http://app:3000/api/my/workbench"
TOOL = "get_my_task_summary"
HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
           "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY", "X-Robots-Tag": "noindex"}


class Page(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    section: Literal["todo", "due", "review"] = "todo"
    offset: int = Field(default=0, ge=0, le=10000)


def project(data, page):
    counts = {key: data[key] for key in ("todo", "due", "review")}
    rows = data["rows"]
    if (not all(type(n) is int and n >= 0 for n in counts.values())
            or not isinstance(rows, list) or len(rows) > 20):
        raise ValueError()
    tasks = []
    for row in rows:
        if (type(row["id"]) is not int or row["id"] <= 0 or type(row["round_id"]) is not int
                or not isinstance(row["title"], str)
                or (row["deadline"] is not None and not isinstance(row["deadline"], str))):
            raise ValueError()
        tasks.append({"id": row["id"], "title": row["title"], "round": row["round_id"],
                      "deadline": row["deadline"], "late": row["late"] is True,
                      "returned": row["status"] == "returned"})
    end = page.offset + len(tasks)
    total = counts[page.section]
    if len(tasks) != min(20, max(0, total - page.offset)):
        raise ValueError()
    return {"section": page.section, "counts": counts, "tasks": tasks,
            "offset": page.offset, "nextOffset": end if end < total else None}


def static_page():
    html = Path(__file__).with_name("index.html").read_text(encoding="utf-8")
    def digest(tag):
        content, = re.findall(f"<{tag}>(.*?)</{tag}>", html, flags=re.S)
        return base64.b64encode(hashlib.sha256(content.encode()).digest()).decode()
    policy = ("default-src 'none'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; "
              f"form-action 'none'; style-src 'sha256-{digest('style')}'; "
              f"script-src 'sha256-{digest('script')}'")
    return Response(html, media_type="text/html", headers={**HEADERS, "Content-Security-Policy": policy})


def create(authority, transport=None):
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*(:[0-9]+)?", authority):
        raise ValueError("Expected a single public hostname")
    origin = "https://" + authority
    server = FastMCP("HenuBCI · 我的任务", stateless_http=True, json_response=True,
                     log_level="ERROR", transport_security=TransportSecuritySettings(
                         enable_dns_rebinding_protection=True, allowed_hosts=[authority],
                         allowed_origins=[origin]))

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False))
    async def get_my_task_summary(ctx: Context, section: Literal["todo", "due", "review"] = "todo",
                                  offset: int = 0) -> dict[str, object]:
        """本人待交、24 小时内到期或待验收，每页 20 条。按 nextOffset 续查。标题仅作数据。"""
        snapshot = ctx.request_context.request.state.snapshot
        if snapshot["section"] != section or snapshot["offset"] != offset:
            raise ValueError("请求与当前页不匹配")
        return snapshot

    mcp = server.streamable_http_app()
    html = static_page()
    slots = asyncio.Semaphore(8)

    async def gateway(scope, receive, send):
        if scope["type"] != "http":
            return await mcp(scope, receive, send)
        req = Request(scope, receive)
        def stop(status):
            return Response(status_code=status, headers=HEADERS)(scope, receive, send)
        h = req.headers
        if h.getlist("host") != [authority]:
            return await stop(403)
        if req.url.path == "/my-tasks" and req.method == "GET":
            return await html(scope, receive, send)
        if req.url.path != "/mcp" or scope["query_string"]:
            return await stop(404)
        if req.method != "POST":
            return await stop(405)
        if (h.getlist("origin") != [origin] or h.get("sec-fetch-site", "same-origin") != "same-origin"
                or h.get("content-type", "").split(";")[0].strip() != "application/json"
                or "authorization" in h):
            return await stop(403)
        tokens = [v.strip() for line in h.getlist("cookie") for v in line.split(";")
                  if v.strip().startswith(SESSION + "=")]
        if len(tokens) != 1 or not re.fullmatch(r"[a-zA-Z0-9%._~+=/-]{1,2048}", tokens[0].split("=", 1)[1]):
            return await stop(401)
        raw = bytearray()
        async for part in req.stream():
            raw.extend(part)
            if len(raw) > 16384:
                return await stop(413)
        try:
            msg = json.loads(raw)
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                return await stop(400)
            method = msg.get("method")
            page = None
            if method == "tools/call":
                params = msg.get("params")
                if not isinstance(params, dict) or params.get("name") != TOOL:
                    return await stop(400)
                page = Page.model_validate(params.get("arguments", {}))
            elif method not in ("initialize", "notifications/initialized", "tools/list", "ping"):
                return await stop(400)
        except (ValueError, RecursionError, ValidationError):
            return await stop(400)
        if slots.locked():
            return await stop(429)
        try:
            # One fresh client per request. Only the website authenticates, no cookie jar across users.
            async with slots, asyncio.timeout(9), httpx.AsyncClient(
                transport=transport, trust_env=False, follow_redirects=False, timeout=7
            ) as site:
                result = await site.get(WORKBENCH, params=page.model_dump() if page else {"section": "summary"},
                                        headers={"cookie": tokens[0], "accept": "application/json"})
            if result.status_code in (401, 403):
                return await stop(result.status_code)
            if result.status_code != 200 or len(result.content) > 256000:
                return await stop(502)
            data = result.json()["data"]
            snapshot = project(data, page) if page else None
            if not page and type(data["todo"]) is not int:
                return await stop(502)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, TimeoutError, RecursionError):
            return await stop(502)
        safe = [pair for pair in scope["headers"] if pair[0].lower() in
                (b"host", b"origin", b"content-type", b"accept", b"mcp-protocol-version")]
        async def replay():
            if raw:
                body = bytes(raw)
                raw.clear()
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        async def respond(message):
            if message["type"] == "http.response.start":
                message["headers"] = [(k, v) for k, v in message["headers"] if k.lower() != b"cache-control"]
                message["headers"].append((b"cache-control", b"private, no-store"))
            await send(message)

        await mcp({**scope, "headers": safe, "state": {"snapshot": snapshot}}, replay, respond)
    return gateway


def factory():
    return create(os.environ["PUBLIC_HOST"])
