"""Explicit opt-in business projections. Never forward arbitrary RPCs or local files."""
import asyncio
import inspect
import json
import re
from uuid import uuid4

import httpx
from mcp.server.fastmcp import Context
from pydantic_core import to_jsonable_python

from henubci_mcp.remote_catalog import QUERIES, PROPOSALS, RECEIPTS, EXTRA, CHAT_TOOLS
from henubci_mcp.queries.library import LIBRARY
from henubci_mcp.tasks.operations import Actions
from service import Queries, TOOLS, dispatch
from .claude_auth import digest
from . import chat as delegated


def wrapper(name, chat=False):
    original = getattr(Queries if name in TOOLS or name in LIBRARY else Actions, name)
    params = [inspect.Parameter("ctx", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=Context)]
    params.extend(p for p in inspect.signature(original).parameters.values()
                  if p.name not in ("self", "request_id")
                  and (name, p.name) != ("get_daily_briefing", "task_ids"))

    async def invoke(ctx: Context, **kwargs) -> dict[str, object]:
        return await ctx.request_context.request.state.call("business", name, kwargs)

    invoke.__name__ = name
    invoke.__signature__ = inspect.Signature(params, return_annotation=dict[str, object])
    invoke.__annotations__ = {p.name: p.annotation for p in params} | {"return": dict[str, object]}
    invoke.__doc__ = inspect.getdoc(original)
    if name == "get_daily_briefing":
        invoke.__doc__ = "本人北京时间今日简报。仅查询网站数据，不读取本机历史。"
    if name == "get_work_record_detail":
        invoke.__doc__ = "查询本人工作记录当前正文与修订号。远程查询不保存跨请求的观察历史。"
    if chat and name == delegated.CREATE:
        invoke.__doc__ += (" 先查权限，原样展示 chatConfirmation。等待本人单独答复，同次授权相同参数只查原编号。"
                           "暂缓或超时后如本人要求继续，须用 get_operation_preview 重新核对。")
    elif name in PROPOSALS:
        invoke.__doc__ += " 仅生成待本人独立确认的预览。同次授权相同参数复用原编号。"
    return invoke


def register(server, previews, read, draft, *, chat=False, library=False):
    visible = QUERIES | EXTRA if previews else QUERIES
    if chat:
        delegated.register(server, read)
        visible = QUERIES | (CHAT_TOOLS - {delegated.DECIDE, delegated.WAIT})
    if library:
        visible = set(LIBRARY)
    for name in sorted(visible):
        server.tool(annotations=draft if name in PROPOSALS else read)(wrapper(name, chat))


def clean(value):
    if isinstance(value, list):
        return [clean(item) for item in value]
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items() if k.lower() not in {
            "cookie", "token", "access_token", "refresh_token", "authorization", "password",
            "ticket", "chatticket", "grant", "proof", "studentno", "email", "secret", "session", "storagekey", "path",
        }}
    return value


async def run(site, grant, me, valid, name, values):
    scopes = grant.scope.split()
    if name in LIBRARY:
        if set(scopes) != {"personal:read", "knowledge:read"} or "request_id" in values or not valid():
            raise ValueError()
        return await _dispatch(site, grant, me, valid, name, values)
    if "workspace:read" not in scopes or "request_id" in values or not valid():
        raise ValueError()
    if "tasks:chat" in scopes and name in CHAT_TOOLS | {"get_my_permissions"}:
        if type(me) is not int or me <= 0:
            raise ValueError()
        out = await delegated.run(_dispatch, site, grant, me, valid, name, to_jsonable_python(values),
                                  reserve=_reserve)
        return {**out, "remoteChat": True}
    if name not in QUERIES and (name not in EXTRA or "workspace:prepare" not in scopes):
        raise ValueError()
    return await _dispatch(site, grant, me, valid, name, values)


def _reserve(grant, name, args):
    """Normalize once and assign the request ID before any request can leave."""
    if name in ("prepare_create_task", "prepare_reopen_task", "prepare_change_deadline") and args.get("deadline") is not None:
        from henubci_mcp.tasks.language import deadline_at
        try:
            args["deadline"] = deadline_at(args["deadline"])
        except (ValueError, OverflowError):
            return None
    fingerprint = digest(json.dumps([name, args], sort_keys=True, allow_nan=False))
    repeated = fingerprint in grant.operations
    if not repeated:
        if len(grant.operations) >= 40:
            raise ValueError()
        grant.operations[fingerprint] = str(uuid4())
    args["request_id"] = grant.operations[fingerprint]
    return repeated


async def _dispatch(site, grant, me, valid, name, values, chat=None):
    scopes = grant.scope.split()
    if not valid():
        raise ValueError()
    args = to_jsonable_python(values)
    if name in RECEIPTS and args["operation_id"] not in grant.operations.values():
        raise ValueError("仅可查询本次授权生成的预览")
    if name in PROPOSALS and chat is None and _reserve(grant, name, args) is None:
        return delegated.deadline_prompt()

    # The website determines the numeric member id. Never infer it from a name.
    library = name in LIBRARY
    if me is None and not library:  # Legacy task sites may omit memberId in the summary.
        me = (await site.request(grant.cookie, "", command={"method": "permissions"}))["data"]["memberId"]
    if type(me) is not int or me <= 0 or not valid():
        raise ValueError()
    loop = asyncio.get_running_loop()
    active = True
    budget = 36
    attempted = False

    async def fetch(request):
        nonlocal budget, attempted
        budget -= 1
        if not active or not valid() or budget < 0:
            raise ValueError()
        path = request.url.path
        extra = {}
        if library:
            if (request.method != "POST" or path != "/api/mcp/knowledge" or request.url.query
                    or "knowledge:read" not in scopes):
                raise ValueError()
        elif request.method == "GET":
            if not re.fullmatch(
                rf"/api/(my/workbench|students|students/{me}/(schedule|work)|my/work/[0-9]+|"
                r"tasks/([0-9]+/snapshot|search)|groups|task-files)", path
            ):
                raise ValueError()
        elif request.method == "POST" and path == "/api/mcp/chat":
            if not chat or name != delegated.DECIDE:
                raise ValueError()
            chat.check_decision(args, json.loads(request.content))
            extra = chat.headers()
        elif request.method == "POST" and path == "/api/mcp/tasks":
            body = json.loads(request.content)
            method = body["method"]
            if chat and method in ("permissions", "prepare"):
                extra = chat.headers()
            if method == "prepare":
                if chat and body["input"]["action"] != "create":
                    raise ValueError()
                if name not in PROPOSALS or body["id"] != args["request_id"]:
                    raise ValueError()
                attempted = True
            elif method in ("preview", "status"):
                if name not in RECEIPTS | {delegated.DECIDE} or body["id"] != args["operation_id"]:
                    raise ValueError()
            elif method not in ("actions", "permissions"):
                raise ValueError()
        elif request.method != "POST" or path not in ("/api/availability/query", "/api/notifications/search"):
            raise ValueError()
        headers = {**extra, "cookie": grant.cookie, "origin": site.origin, "accept": "application/json"}
        if request.method == "POST":
            headers["content-type"] = "application/json"
        async with httpx.AsyncClient(base_url="http://app:3000", headers=headers, timeout=55 if library else 6,
                                     transport=site.transport, trust_env=False, follow_redirects=False) as client:
            async with client.stream(request.method, path, params=request.url.params,
                                     content=request.content) as response:
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(data) + len(chunk) > 512000:
                        raise ValueError()
                    data.extend(chunk)
                if not valid() or not active:
                    raise ValueError()
                return httpx.Response(response.status_code, content=bytes(data),
                                      headers={"content-type": response.headers.get("content-type", "")})

    def call(request):
        future = asyncio.run_coroutine_threadsafe(fetch(request), loop)
        try:
            return future.result(timeout=57 if library else 8)
        finally:
            future.cancel()

    tickets = dict(chat.tickets) if chat else {}

    def worker():
        with httpx.Client(base_url=site.origin, trust_env=False, transport=httpx.MockTransport(call)) as client:
            q = Queries(client, me)
            q.library_read = library
            q.task_proposals = not library  # Only allowlisted Actions are dispatched, including read-only permissions.
            if chat:
                q.remote_chat = True
                q.chat_client, q.chat_grant, q.chat_tickets = chat.client, chat.signature, tickets
            return dispatch(q, name, args)

    try:
        result = await asyncio.to_thread(worker)
    finally:
        active = False
        if chat and name == delegated.CREATE and not attempted:
            # A local validation or roster lookup can stop before preparation.
            # No request left, so the next attempt has no receipt to recover.
            for fingerprint, key in grant.operations.items():
                if key == args["request_id"]:
                    del grant.operations[fingerprint]
                    break
    if not valid():
        raise ValueError()
    if "error" in result:
        if chat and name == delegated.CREATE and not attempted:
            return {"state": "needs_input", "executed": False,
                    "notice": "未生成草稿。请核对成员和任务内容。"}
        if chat and name in CHAT_TOOLS:
            return delegated.unknown(args.get("operation_id") or args["request_id"])
        if name in PROPOSALS:
            return {"operationId": args["request_id"], "state": "unverified",
                    "notice": "未核实预览。请检查参数和权限，先查回执，不要重复创建。"}
        raise ValueError()
    out = clean(result["data"])
    if chat and name == delegated.CREATE:
        chat.tickets = tickets
    if out.get("state") == "needs_input":
        return {**out, "executed": False} if name in PROPOSALS else out
    if name == "get_my_permissions":
        if chat:
            if out.get("chatActions") != ["create"] or not out.get("canCreate"):
                raise ValueError()
            return {**out, "chatExecution": True, "canUpload": False}
        if "workspace:prepare" not in scopes or out.get("canPrepare") is False:
            return {"canPrepare": False, "canCreate": False, "canUpload": False,
                    "notice": "当前连接仅可查询。任务操作权限以本人在网站看到的为准。"}
        out["requiresBrowserConfirmation"] = True
        out["canPrepare"] = True
    if "workspace:prepare" not in scopes and name in ("get_task_actions", "get_delivery_plan"):
        out["canPrepare"] = False
        out["guidance"] = ("现有任务仅供查询，可以另行布置新任务。" if "tasks:chat" in scopes else
                           "以下是本人在网站上的可选操作。本次连接只读。")
        if name == "get_delivery_plan":
            out["suggestions"] = [{"goal": step["goal"]} for step in out["suggestions"]]
    if not chat and name in PROPOSALS | RECEIPTS:
        if out["state"] == "pending":
            out["notice"] = "尚未执行。仅限本人在独立会话登录并核对。AI 不得访问或代确认。"
        out["executed"] = out["state"] == "done"
    return out
