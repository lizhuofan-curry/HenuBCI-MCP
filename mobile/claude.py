"""Separate Streamable HTTP entry point for the Claude connector."""

import asyncio
import json
import os
import re
from contextlib import AsyncExitStack, suppress
from datetime import UTC, datetime
from typing import Annotated
from uuid import uuid4

import httpx
from mcp.server.fastmcp import Context
from henubci_mcp.tasks.presentation import ConversationServer
from henubci_mcp.tasks.language import Section
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from .app import HEADERS, Page, project
from .claude_auth import AUTH, PRM, RESOURCE, SCOPE, Provider, digest, error

READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
DRAFT = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
)


class SignedOut(Exception):
    pass


class Site:
    def __init__(self, origin, transport):
        self.origin = origin
        self.transport = transport

    async def request(self, cookie, path, *, params=None, command=None):
        # No inbound headers, bearer tokens, user-provided origins or shared cookie jar.
        headers = {"cookie": cookie, "origin": self.origin, "accept": "application/json"}
        async with httpx.AsyncClient(
            base_url="http://app:3000",
            transport=self.transport,
            headers=headers,
            trust_env=False,
            follow_redirects=False,
            timeout=6,
        ) as client:
            if command is None:
                result = await client.get(path, params=params)
            else:
                result = await client.post("/api/mcp/tasks", json=command)
        if result.status_code == 401:
            raise SignedOut()
        if result.status_code != 200 or len(result.content) > 256000:
            raise ValueError("站点拒绝或暂时无法处理请求")
        return result.json()

    async def check(self, cookie):
        result = await self.request(cookie, "/api/my/workbench", params={"section": "summary"})
        if type(result["data"]["todo"]) is not int:
            raise ValueError()

        return result["data"].get("memberId")

    async def active(self, cookie):
        try:
            await self.check(cookie)
            return True
        except SignedOut:
            return False

    async def identity(self, cookie):
        try:
            await self.check(cookie)
            result = await self.request(cookie, "/api/auth/get-session")
            if not result:
                return None
            user = result["user"]
            if not all(isinstance(user.get(k), str) and user[k] for k in ("id", "name")):
                raise ValueError()
            return user["id"], user["name"]
        except SignedOut:
            return None

    async def members(self, grant, name):
        if (
            not re.fullmatch(r"[^\W\d_][^\W\d_ ·.-]{0,39}(?:[ ·.-][^\W\d_]+)*", name)
            or not 2 <= len(name) <= 40
        ):
            raise ValueError("请提供完整姓名")
        rows = (await self.request(grant.cookie, "/api/students", params={"q": name}))["data"]
        return [
            {"id": m["id"], "name": name}
            for m in rows
            if m["name"] == name and type(m["id"]) is int and m["id"] > 0
        ][:10]

    async def draft(self, grant, title, description, names, deadline, still_valid):
        if not title.strip() or not description.strip() or len(names) != len(set(names)):
            raise ValueError()
        if deadline is not None:
            from henubci_mcp.tasks.language import deadline_at
            try:
                when = datetime.fromisoformat(deadline_at(deadline))
            except ValueError:
                return {"error":"请给出准确的北京时间，如下周五下午五点，或带时区 ISO 时间。"}
            if not when.tzinfo or when <= datetime.now(UTC):
                return {"error": "截止时间须在未来，并明确时区，如北京时间 +08:00。"}
            deadline = when.astimezone(UTC).isoformat()
        ids = []
        for name in names:
            matches = await self.members(grant, name)
            if len(matches) != 1:
                return {"state":"needs_input", "field":"member", "executed":False, "name":name,
                        "reason":"ambiguous" if matches else "not_found", "candidates":matches,
                        "error":"未找到唯一匹配的执行人，请核实姓名或在网站处理重名。"}
            ids.append(matches[0]["id"])
        if not still_valid():
            raise SignedOut()
        task = {
            "title": title.strip(),
            "description": description.strip(),
            "deadline": deadline,
            "kind": "assigned",
            "delivery": "individual",
            "directIds": sorted(ids),
            "groupIds": [],
            "fileIds": [],
            "capacity": None,
        }
        fingerprint = digest(json.dumps(task, sort_keys=True))
        if fingerprint not in grant.drafts:
            if len(grant.drafts) >= 40:
                return {"error": "本次授权的预览数量已达上限。"}
            grant.drafts[fingerprint] = str(uuid4())
        key = grant.drafts[fingerprint]
        result = await self.operation(grant, key, {"action": "create", "task": task})
        if result["state"] in ("expired", "declined"):
            grant.drafts.pop(fingerprint, None)
        return result

    async def operation(self, grant, key, proposal=None):
        if key not in grant.drafts.values():
            return {"error": "仅可查询本次授权生成的预览。"}
        command = {"method": "status", "id": key}
        if proposal:
            command.update(method="prepare", input=proposal)
        data = (await self.request(grant.cookie, "/api/mcp/tasks", command=command))["data"]
        state = data["state"]
        if (
            data["operationId"] != key
            or data["action"] != "create"
            or state not in ("pending", "done", "declined", "expired")
        ):
            raise ValueError()
        out = {"operationId": key, "state": state, "published": state == "done"}
        if state == "pending":
            out.update(
                expiresAt=data["expiresAt"],
                confirmUrl=self.origin + "/mcp/confirm/" + key,
                notice="尚未发布。请本人复制链接到无痕窗口，独立登录同一账号，返回链接核对确认。AI 不得打开链接或确认。",
            )
        elif state == "done":
            out.update(taskId=data["result"]["taskId"], confirmedAt=data["result"]["confirmedAt"])
        return out


def build_tools(host, resource=RESOURCE, *, general=False, previews=True, workspace=False):
    from henubci_mcp.guides import instructions, register_guides
    from henubci_mcp.remote_catalog import BASIC, QUERIES, LEGACY_DRAFT, EXTRA
    visible = set(BASIC) if general else {"get_my_task_summary"}
    if workspace:
        visible.update(QUERIES)
    if previews:
        visible.update(LEGACY_DRAFT)
        if workspace:
            visible.update(EXTRA)
    server = ConversationServer(
        "HenuBCI" if general else "HenuBCI · Claude",
        stateless_http=True,
        json_response=True,
        streamable_http_path=resource,
        log_level="ERROR",
        instructions=(instructions(visible, remote=True, previews=previews)
                      + "远程连接无需安装本地程序。按北京时间回答。"
                      + ("仅允许查询。" if not previews else
                         "仅在明确要求时准备草稿。展示确认链接，不得访问或代确认。只有 done 回执表示发布成功。")),
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[host],
            allowed_origins=["https://" + host, "https://claude.ai"],
        ),
    )

    @server.tool(annotations=READ)
    async def get_my_task_summary(
        ctx: Context,
        section: Section = "todo",
        offset: Annotated[int, Field(ge=0, le=10000, strict=True)] = 0,
    ) -> dict[str, object]:
        """本人待交 todo、未来 24 小时截止 due 或待我验收 review，每页 20 项，按 nextOffset 续查。"""
        return await ctx.request_context.request.state.call(
            "summary", Page(section=section, offset=offset)
        )

    if general:
        @server.tool(annotations=READ)
        async def get_today_courses(
            ctx: Context,
            offset: Annotated[int, Field(ge=0, le=10000, strict=True)] = 0,
        ) -> dict[str, object]:
            """北京时间今日本人课程，每页最多 20 节。"""
            return await ctx.request_context.request.state.call("courses", offset)

    if general:
        register_guides(server, visible, remote=True, previews=previews)
    if workspace:
        from .business import register
        register(server, previews, READ, DRAFT)

    if not previews:
        return server.streamable_http_app()

    @server.tool(annotations=READ)
    async def find_executor(ctx: Context, name: str) -> dict[str, object]:
        """按执行人完整姓名精确核对，不得枚举。重名请在网站处理。"""
        return await ctx.request_context.request.state.call("members", name)

    @server.tool(annotations=DRAFT)
    async def prepare_task(
        ctx: Context,
        title: Annotated[str, Field(min_length=1, max_length=120)],
        description: Annotated[str, Field(min_length=1, max_length=4000)],
        executor_names: Annotated[list[str], Field(min_length=1, max_length=8)],
        deadline: str | None = None,
    ) -> dict[str, object]:
        """仅本人明确要求布置时生成指定成员各自提交的预览。填完整姓名，截止时间用北京时间如明天下午五点或含时区 ISO 8601，未指定可留空。必须展示确认链接，未确认不算发布。"""
        return await ctx.request_context.request.state.call(
            "draft", title, description, executor_names, deadline
        )

    @server.tool(annotations=READ)
    async def get_task_receipt(ctx: Context, operation_id: str) -> dict[str, object]:
        """查询本次授权创建的预览回执。只有 done 表示已发布。"""
        return await ctx.request_context.request.state.call("operation", operation_id)

    return server.streamable_http_app()


def create(host, transport=None, *, provider=Provider):
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*(:[0-9]+)?", host):
        raise ValueError("Expected an HTTPS hostname")
    origin = "https://" + host
    auth = provider(origin)
    general = provider is not Provider
    resource = auth.resource[len(origin):]
    prefix = auth.prefix if general else AUTH
    challenge_scope = auth.scopes if general else SCOPE
    site = Site(origin, transport)
    drafts = not general or "tasks:prepare" in auth.scopes.split()
    app = build_tools(host, resource, general=general, previews=drafts)
    reader = build_tools(host, resource, general=True, previews=False) if general and drafts else None
    expanded = {write: build_tools(host, resource, general=True, previews=write, workspace=True)
                for write in ((False, True) if drafts else (False,))} if general else {}
    slots = asyncio.Semaphore(8)

    async def cleanup():
        while True:
            await asyncio.sleep(60)
            auth.cleanup()

    async def gateway(scope, receive, send):
        if scope["type"] == "lifespan":
            job = asyncio.create_task(cleanup())
            try:
                async with AsyncExitStack() as stack:
                    for extra in [reader, *expanded.values()]:
                        if extra is not None:
                            await stack.enter_async_context(extra.router.lifespan_context(extra))
                    return await app(scope, receive, send)
            finally:
                job.cancel()
                with suppress(asyncio.CancelledError):
                    await job
        if scope["type"] != "http":
            return
        req = Request(scope, receive)
        h = req.headers

        def stop(status, **headers):
            return Response(status_code=status, headers={**HEADERS, **headers})(scope, receive, send)

        def challenge():
            return stop(
                401,
                **{
                    "WWW-Authenticate": f'Bearer resource_metadata="{origin}{PRM}{resource}", scope="{challenge_scope}"'
                },
            )

        if h.getlist("host") != [host]:
            return await stop(403)
        path = req.url.path
        auth.cleanup()
        meta = auth.metadata(path)
        if meta and req.method in ("GET", "HEAD"):
            return await JSONResponse(meta, headers=HEADERS)(scope, receive, send)
        if req.method == "GET" and path == prefix + "/authorize":
            return await auth.start(req)(scope, receive, send)
        if slots.locked():
            return await stop(429)
        async with slots:
            if general and path == prefix + "/register" and req.method == "POST":
                result = await auth.register(req)
                return await result(scope, receive, send)
            if path == resource:
                if scope["query_string"] or h.getlist("origin") not in (
                    [],
                    [origin],
                    [origin if general else "https://claude.ai"],
                ):
                    return await stop(403)
                grant = auth.access(req)
                if not grant:
                    return await challenge()
                previews = not general or "tasks:prepare" in grant.scope.split()
                handler = app if previews or not drafts else reader
                if general and "workspace:read" in grant.scope.split():
                    handler = expanded["workspace:prepare" in grant.scope.split()]
                if req.method != "POST":
                    return await stop(405, Allow="POST")
                try:
                    async with asyncio.timeout(9):
                        member_id = await site.check(grant.cookie)
                except SignedOut:
                    if auth.grants.get(auth.grant_key(grant.member, grant.client)) is grant:
                        auth.grants.pop(auth.grant_key(grant.member, grant.client))
                    return await challenge()
                except (ValueError, KeyError, TypeError, httpx.HTTPError, TimeoutError):
                    return await stop(502)

                if auth.access(req) is not grant:
                    return await challenge()

                async def execute(action, *args):
                    if auth.access(req) is not grant:
                        raise ValueError("请重新连接")
                    try:
                        async with asyncio.timeout(20):
                            if general and action == "business":
                                from .business import run
                                return await run(site, grant, member_id, lambda: auth.access(req) is grant, *args)
                            if general and action == "courses":
                                from .gateway import courses
                                return await courses(site, grant.cookie, *args)
                            if action == "summary":
                                (page,) = args
                                data = await site.request(
                                    grant.cookie, "/api/my/workbench", params=page.model_dump()
                                )
                                return project(data["data"], page)
                            if not previews:
                                raise ValueError("未授权任务草稿")
                            if action == "members":
                                return {"matches": await site.members(grant, *args)}
                            if action == "draft":
                                return await site.draft(
                                    grant, *args, still_valid=lambda: auth.access(req) is grant
                                )
                            if action != "operation":
                                raise ValueError()
                            return await site.operation(grant, *args)
                    except (SignedOut, ValueError, KeyError, TypeError, httpx.HTTPError, TimeoutError):
                        raise ValueError(
                            "操作未核实。请检查登录、姓名、任务内容与时间，或重试查询回执。"
                        ) from None

                async def call(action, *args):
                    result = await execute(action, *args)
                    # An operator can revoke a grant during an upstream read.
                    if auth.access(req) is not grant:
                        raise ValueError("授权已失效，请重新连接")
                    return result

                safe = [
                    p
                    for p in scope["headers"]
                    if p[0].lower()
                    in (
                        b"host",
                        b"origin",
                        b"content-type",
                        b"content-length",
                        b"accept",
                        b"mcp-protocol-version",
                    )
                ]

                async def reply(message):
                    if message["type"] == "http.response.start":
                        message["headers"] = [
                            (k, v) for k, v in message["headers"] if k.lower() != b"cache-control"
                        ]
                        message["headers"].append((b"cache-control", b"private, no-store"))
                    await send(message)

                return await handler({**scope, "headers": safe, "state": {"call": call}}, receive, reply)

            browser = path in (prefix + "/manage", prefix + "/consent")
            if not browser and path not in (prefix + "/token", prefix + "/revoke"):
                return await stop(404)
            if "authorization" in h:
                return await stop(403)
            form = None
            if req.method == "POST":
                if browser and h.getlist("origin") != [origin]:
                    return await stop(403)
                if h.get("content-type", "").split(";")[0].strip() != "application/x-www-form-urlencoded":
                    return await stop(415)
                if len(await req.body()) > 8192:
                    return await stop(413)
                form = await req.form()
                if len(form.multi_items()) != len(form):
                    return await stop(400)
            elif not browser or req.method != "GET":
                return await stop(405)
            try:
                async with asyncio.timeout(12):
                    if browser:
                        result = await auth.browser(req, site, form)
                    elif path == prefix + "/token":
                        result = await auth.token(req, form, site.active)
                    else:
                        result = auth.revoke(form)
            except (ValueError, KeyError, TypeError, httpx.HTTPError, TimeoutError):
                result = error("temporarily_unavailable", 503)
            return await result(scope, receive, send)

    return gateway


def factory():
    return create(os.environ["PUBLIC_HOST"])
