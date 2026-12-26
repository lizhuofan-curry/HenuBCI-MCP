"""Explicit opt-in business projections. Never forward arbitrary RPCs or local files."""
import asyncio
import inspect
import json
import re
from uuid import uuid4

import httpx
from mcp.server.fastmcp import Context
from pydantic_core import to_jsonable_python

from henubci_mcp.remote_catalog import QUERIES, PROPOSALS, RECEIPTS, EXTRA
from henubci_mcp.tasks.operations import Actions
from service import Queries, TOOLS, dispatch
from .claude_auth import digest


def wrapper(name):
    original = getattr(Queries if name in TOOLS else Actions, name)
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
    if name in PROPOSALS:
        invoke.__doc__ += " 仅生成待本人独立确认的预览。同次授权相同参数复用原编号。"
    return invoke


def register(server, previews, read, draft):
    for name in sorted(QUERIES | EXTRA if previews else QUERIES):
        server.tool(annotations=draft if name in PROPOSALS else read)(wrapper(name))


def clean(value):
    if isinstance(value, list):
        return [clean(item) for item in value]
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items() if k.lower() not in {
            "cookie", "token", "access_token", "refresh_token", "authorization", "password",
            "ticket", "studentno", "email", "secret", "session", "storagekey", "path",
        }}
    return value


async def run(site, grant, me, valid, name, values):
    scopes = grant.scope.split()
    if ("workspace:read" not in scopes or name not in QUERIES | EXTRA
            or (name in EXTRA and "workspace:prepare" not in scopes)
            or "request_id" in values or not valid()):
        raise ValueError()
    args = to_jsonable_python(values)
    if name in RECEIPTS and args["operation_id"] not in grant.operations.values():
        raise ValueError("仅可查询本次授权生成的预览")
    if name in ("prepare_create_task", "prepare_reopen_task", "prepare_change_deadline") and args.get("deadline") is not None:
        from henubci_mcp.tasks.language import deadline_at
        try:
            args["deadline"] = deadline_at(args["deadline"])
        except ValueError:
            return {"state":"needs_input", "field":"deadline", "executed":False,
                    "notice":"未生成草稿。请提供准确的北京时间，如下周五下午五点，或带时区 ISO 时间。"}
    if name in PROPOSALS:
        fingerprint = digest(json.dumps([name, args], sort_keys=True, allow_nan=False))
        if fingerprint not in grant.operations:
            if len(grant.operations) >= 40:
                raise ValueError()
            grant.operations[fingerprint] = str(uuid4())
        args["request_id"] = grant.operations[fingerprint]

    # The website determines the numeric member id. Never infer it from a name.
    if me is None:  # Older websites did not return memberId in the authenticated summary.
        me = (await site.request(grant.cookie, "", command={"method": "permissions"}))["data"]["memberId"]
    if type(me) is not int or me <= 0 or not valid():
        raise ValueError()
    loop = asyncio.get_running_loop()
    active = True
    budget = 36

    async def fetch(request):
        nonlocal budget
        budget -= 1
        if not active or not valid() or budget < 0:
            raise ValueError()
        path = request.url.path
        if request.method == "GET":
            if not re.fullmatch(
                rf"/api/(my/workbench|students|students/{me}/(schedule|work)|my/work/[0-9]+|"
                r"tasks/([0-9]+/snapshot|search)|groups|task-files)", path
            ):
                raise ValueError()
        elif request.method == "POST" and path == "/api/mcp/tasks":
            body = json.loads(request.content)
            method = body["method"]
            if method == "prepare":
                if name not in PROPOSALS or body["id"] != args["request_id"]:
                    raise ValueError()
            elif method in ("preview", "status"):
                if name not in RECEIPTS or body["id"] != args["operation_id"]:
                    raise ValueError()
            elif method not in ("actions", "permissions"):
                raise ValueError()
        elif request.method != "POST" or path not in ("/api/availability/query", "/api/notifications/search"):
            raise ValueError()
        headers = {"cookie": grant.cookie, "origin": site.origin, "accept": "application/json"}
        if request.method == "POST":
            headers["content-type"] = "application/json"
        async with httpx.AsyncClient(base_url="http://app:3000", headers=headers, timeout=6,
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
            return future.result(timeout=8)
        finally:
            future.cancel()

    def worker():
        with httpx.Client(base_url=site.origin, trust_env=False, transport=httpx.MockTransport(call)) as client:
            q = Queries(client, me)
            q.task_proposals = True  # Only allowlisted Actions are dispatched, including read-only permissions.
            return dispatch(q, name, args)

    try:
        result = await asyncio.to_thread(worker)
    finally:
        active = False
    if not valid():
        raise ValueError()
    if "error" in result:
        if name in PROPOSALS:
            return {"operationId": args["request_id"], "state": "unverified",
                    "notice": "未核实预览。请检查参数和权限，先查回执，不要重复创建。"}
        raise ValueError()
    out = clean(result["data"])
    if out.get("state") == "needs_input":
        return {**out, "executed": False} if name in PROPOSALS else out
    if name == "get_my_permissions":
        if "workspace:prepare" not in scopes or out.get("canPrepare") is False:
            return {"canPrepare": False, "canCreate": False, "canUpload": False,
                    "notice": "当前连接仅可查询。任务操作权限以本人在网站看到的为准。"}
        out["requiresBrowserConfirmation"] = True
        out["canPrepare"] = True
    if "workspace:prepare" not in scopes and name in ("get_task_actions", "get_delivery_plan"):
        out["canPrepare"] = False
        out["guidance"] = "以下是本人在网站上的可选操作。本次连接只读。"
        if name == "get_delivery_plan":
            out["suggestions"] = [{"goal": step["goal"]} for step in out["suggestions"]]
    if name in PROPOSALS | RECEIPTS:
        if out["state"] == "pending":
            out["notice"] = "尚未执行。仅限本人在独立会话登录并核对。AI 不得访问或代确认。"
        out["executed"] = out["state"] == "done"
    return out
