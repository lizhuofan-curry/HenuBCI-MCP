"""Short-lived delegated creation. Proofs and selection never leave the gateway."""
import asyncio
import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Annotated, Literal
from uuid import uuid4

import httpx
from mcp.server.fastmcp import Context
from mcp.types import ToolAnnotations
from pydantic import Field

from henubci_mcp.tasks.operations import Key

DECIDE = "decide_operation_in_chat"
WAIT = "wait_operation_result"
CREATE = "prepare_create_task"
PREVIEW = "get_operation_preview"
STATUS = "get_operation_status"
CHOICES = {"确认": "accept", "拒绝": "decline", "暂缓": "cancel", "取消": "cancel"}


def register(server, read):
    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True,
                                             idempotentHint=False, openWorldHint=True))
    async def decide_operation_in_chat(
        ctx: Context, operation_id: Key,
        decision: Literal["确认", "拒绝", "暂缓", "取消", "accept", "decline", "cancel"],
    ) -> dict[str, object]:
        """只用刚展示完整摘要的原编号和用户下一条单独明确的答复。确认会立即发布并可能通知成员，拒绝作废，暂缓或取消保留草稿。不代答，不重试。"""
        return await ctx.request_context.request.state.call("business", DECIDE, {
            "operation_id": operation_id, "decision": CHOICES.get(decision, decision)})

    @server.tool(annotations=read)
    async def wait_operation_result(
        ctx: Context, operation_id: Key, seconds: Annotated[int, Field(strict=True, ge=1, le=10)] = 10,
    ) -> dict[str, object]:
        """只等待并查询原回执，最多 10 秒。等待超时并非草稿已过期。继续前重新展示完整预览。"""
        return await ctx.request_context.request.state.call("business", WAIT, {
            "operation_id": operation_id, "seconds": seconds})


@dataclass(repr=False)
class Chat:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    client: str = field(default_factory=lambda: uuid4().hex)
    signature: str = ""
    tickets: dict = field(default_factory=dict)
    current: str | None = None
    selection: int = 0
    # The website stores business outcomes. These non-terminal UI reasons
    # are local to the authorization and cleared by an explicit fresh preview.
    paused: dict = field(default_factory=dict)

    async def bind(self, site, grant, member, valid):
        expires = grant.until * 1000
        if not valid() or not 0 < expires - time.time() * 1000 <= 900000:
            raise ValueError()
        if self.signature:
            return
        headers = {"origin": site.origin, "cookie": grant.cookie,
                   "x-henubci-gateway-key": os.environ["MCP_REMOTE_CHAT_SECRET"]}
        async with httpx.AsyncClient(base_url="http://app:3000", transport=site.transport, headers=headers,
                                     timeout=6, trust_env=False, follow_redirects=False) as client:
            async with client.stream("POST", "/api/mcp/remote-grant", json={
                    "client": self.client, "memberId": member, "expires": expires}) as res:
                if res.status_code != 200:
                    raise ValueError()
                raw = bytearray()
                async for chunk in res.aiter_bytes():
                    if len(raw) + len(chunk) > 4096:
                        raise ValueError()
                    raw.extend(chunk)
        envelope = json.loads(raw)
        data = envelope.get("data") if isinstance(envelope, dict) else None
        if (not valid() or expires <= time.time() * 1000 or not isinstance(data, dict)
                or type(data.get("memberId")) is not int or data["memberId"] != member
                or not isinstance(data.get("grant"), str)
                or not re.fullmatch(str(expires) + r"\.[0-9a-f]{64}", data["grant"])):
            raise ValueError()
        self.signature = data["grant"]

    def headers(self):
        return {"x-henubci-chat-grant": self.signature, "x-henubci-chat-client": self.client}

    def check_decision(self, args, body):
        key = args["operation_id"]
        if (key not in self.tickets or args["decision"] not in ("accept", "decline", "cancel")
                or body != {"id": key, "choice": args["decision"], "proof": self.tickets[key][1]}):
            raise ValueError()


def unknown(key):
    return {"state": "unverified", "operationId": key, "chatExecution": False,
            "notice": "⚠️ 结果未核实。只查原编号回执，不要重发决定或新建草稿。"}


def deadline_prompt():
    return {"state": "needs_input", "field": "deadline", "executed": False,
            "notice": "未生成草稿。请提供准确的北京时间，如下周五下午五点，或带时区 ISO 时间。"}


def matches(out, key):
    if not isinstance(out, dict) or out.get("operationId") != key or out.get("action") != "create":
        return False
    state = out.get("state")
    result = out.get("result")
    if state == "done":
        return (isinstance(result, dict) and type(result.get("taskId")) is int
                and result["taskId"] > 0 and "declined" not in result and "expired" not in result)
    if state == "declined":
        return (isinstance(result, dict) and result.get("declined") is True
                and "taskId" not in result and "expired" not in result)
    if state == "expired":
        return result is None or (isinstance(result, dict) and result.get("expired") is True
                                  and "taskId" not in result and "declined" not in result)
    return state == "pending" and result is None


def receipt(out, *, missing_ticket=False):
    state = out["state"]
    if state == "pending":
        out.pop("confirmationUrl", None)
        if not out.get("preview"):
            out.pop("chatConfirmation", None)
            out["chatExecution"] = False
            if missing_ticket:
                out["notice"] = "⚠️ 未发布。本次连接无法确认这份草稿，请等待到期，不要重发。"
            elif out.get("chatDecision") == "cancel":
                out["notice"] = "⏸️ 已暂缓，草稿保留至到期。"
            elif out.get("timedOut"):
                out["notice"] = "⏳ 等待超时，未发布。请重新查看原草稿后再决定。"
            else:
                out["notice"] = "📝 尚未发布，请先查看原草稿。"
    elif state == "done":
        out["notice"] = f"✅ 已发布，任务编号 {out['result']['taskId']}。"
    else:
        out["notice"] = "❌ 已拒绝，未发布。" if state == "declined" else "⌛ 草稿已过期，未发布。"
    return {**out, "executed": state == "done"}


async def run(dispatch, site, grant, member, valid, name, args, *, reserve=None):
    if grant.chat is None:
        grant.chat = Chat()
    chat = grant.chat
    key = args.get("operation_id")
    if name in (WAIT, DECIDE, PREVIEW, STATUS) and key not in grant.operations.values():
        raise ValueError()
    # A queued reply predating the preview in progress is not a reply to it,
    # even if the same operation is being viewed a second time.
    selection = chat.selection
    wait_id = object() if name == WAIT else None
    if wait_id is not None:
        async with chat.lock:
            if not valid():
                raise ValueError()
            if chat.current == key and selection == chat.selection:
                chat.current = None
                chat.paused[key] = wait_id
        await asyncio.sleep(args["seconds"])
        name, args = STATUS, {"operation_id": key}
    async with chat.lock:
        if not valid():
            raise ValueError()
        if name == CREATE:
            # Only an explicit preview can resume a paused or displaced draft.
            # A repeated prepare must never send another write, even when the
            # original response was lost and the website has no receipt yet.
            previous, chat.current = chat.current, None
            await chat.bind(site, grant, member, valid)
            repeated = reserve(grant, name, args)
            if repeated is None:
                return deadline_prompt()
            key = args["request_id"]
            if repeated:
                name = PREVIEW if key == previous else STATUS
                if name == STATUS:
                    chat.current = previous
                args = {"operation_id": key}
        elif name == PREVIEW:
            chat.current = None
            if chat.paused.get(key) == "unverified":
                name = STATUS
        if name in ("get_my_permissions", DECIDE):
            await chat.bind(site, grant, member, valid)
        if name == DECIDE:
            if key != chat.current or key not in chat.tickets or selection != chat.selection:
                # Stale or replayed replies only consult the original receipt.
                name, args = STATUS, {"operation_id": key}
            else:
                chat.current = None
                # Even cancellation of this coroutine leaves the draft in
                # receipt-only mode until an original status read succeeds.
                chat.paused[key] = "unverified"
        if name == "get_my_permissions":
            return await dispatch(site, grant, member, valid, name, args, chat)
        try:
            result = await dispatch(site, grant, member, valid, name, args, chat)
        except (httpx.HTTPError, TimeoutError):
            result = unknown(key)
        if not valid():
            raise ValueError()
        if name == CREATE and isinstance(result, dict) and result.get("state") == "needs_input":
            return result
        if not matches(result, key):
            if chat.current == key and selection == chat.selection:
                chat.current = None
            return unknown(key)
        if name == DECIDE:
            try:
                checked = await dispatch(site, grant, member, valid, STATUS, {"operation_id": key}, chat)
            except (httpx.HTTPError, TimeoutError):
                return unknown(key)
            if not valid():
                raise ValueError()
            if (not matches(checked, key) or checked["state"] != result["state"]
                    or checked.get("result") != result.get("result")):
                return unknown(key)
            if args["decision"] == "cancel" and result.get("chatDecision") == "cancel":
                chat.paused[key] = "cancel"
            result = checked
        if result["state"] != "pending" or name not in (CREATE, PREVIEW):
            # Status-only reads must never offer or re-enable a decision.
            for field in ("chatConfirmation", "confirmationUrl", "preview"):
                result.pop(field, None)
            result["chatExecution"] = False
        if result["state"] != "pending":
            chat.tickets.pop(key, None)
            chat.paused.pop(key, None)
            if chat.current == key:
                chat.current = None
        elif name in (CREATE, PREVIEW):
            if (key not in chat.tickets or not result.get("preview") or not result.get("chatExecution")
                    or result.get("action") != "create" or not result.get("chatConfirmation")):
                return unknown(key)
            chat.current = key
            chat.selection += 1
            chat.paused.pop(key, None)
        elif chat.paused.get(key) == "unverified":
            chat.paused.pop(key)
        elif chat.paused.get(key) == "cancel":
            result.update(chatDecision="cancel", reason="chat_cancelled")
        elif chat.paused.get(key) == "timeout" or (wait_id is not None and chat.paused.get(key) is wait_id):
            chat.paused[key] = "timeout"
            result.update(timedOut=True, reason="wait_timeout")
        return receipt(result, missing_ticket=key not in chat.tickets)
