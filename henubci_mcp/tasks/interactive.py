"""Host-only MCP elicitation. No call accepts decisions, files, credentials or tickets."""

import asyncio
import json
import os
import stat
import time
from typing import Annotated

from mcp.server.fastmcp import Context
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .approval import PAIR, QUICK_ACTIONS, display
from .operations import Key

INTERACTIVE = (
    "request_attachment_cleanup",
    "request_henu_sync",
    "pair_confirmation_client",
    "request_task_confirmation",
    "request_attachment_upload",
    "wait_operation_result",
)


class HostForm(BaseModel):
    # Codex accepts only primitive form fields. Keep strict validation on
    # responses, but omit Pydantic's non-protocol root title/additionalProperties.
    @classmethod
    def model_json_schema(cls, **kwargs):
        schema = super().model_json_schema(**kwargs)
        return {k: schema[k] for k in ("type", "properties", "required")}


class Pair(HostForm):
    model_config = ConfigDict(strict=True, extra="forbid")
    trusted: bool = Field(description="我已在终端核对配对，当前客户端由本人逐项决策")


class Decision(HostForm):
    model_config = ConfigDict(strict=True, extra="forbid")
    suffix: str = Field(
        title="本次操作编号末 6 位（必填）",
        description="核对预览后输入 6 位小写字母或数字，切换到确认框前检查输入框内容。",
        # Tell the host to validate before submission. Still handle empty strings
        # from hosts that ignore these constraints without losing the channel.
        json_schema_extra={"minLength": 6, "maxLength": 6},
    )
    approve: bool = Field(
        title="本人已核对，确认执行",
        description="勾选并提交会执行上述操作。未勾选不执行，拒绝按钮会作废草稿，取消保留草稿。",
    )


class QuickDecision(HostForm):
    model_config = ConfigDict(strict=True, extra="forbid")
    approve: bool = Field(
        title="本人已核对，确认执行本次操作",
        description="勾选并提交才会执行，取消保留原草稿，拒绝作废。",
    )


def form_decision(answer, operation_id, *, quick=False):
    """Return a safe diagnostic without echoing any part of the user's input."""
    if answer.action == "decline":
        return "decline", None
    if answer.action != "accept":
        return "cancel", ("form_cancelled", "客户端取消了表单。")
    if not answer.data.approve:
        return "cancel", ("unchecked", "未收到确认勾选。")
    if quick:
        return "accept", None
    if not answer.data.suffix.strip():
        return "cancel", ("empty_suffix", "已收到勾选，但客户端传回的编号为空。")
    if answer.data.suffix != operation_id[-6:]:
        return "cancel", ("suffix_mismatch", "收到的编号与本次操作编号末 6 位不一致。")
    return "accept", None


def forms(ctx):
    params = ctx.session.client_params
    caps = params.capabilities.elicitation if params else None
    return caps is not None and (
        getattr(caps, "form", None) is not None or getattr(caps, "url", None) is None
    )


def register_interactive(mcp, call):
    lock = asyncio.Lock()
    reader = writer = host = None

    def disconnect():
        nonlocal reader, writer, host
        if writer:
            writer.close()
        reader = writer = host = None

    async def recv():
        line = await asyncio.wait_for(reader.readline(), timeout=120)
        if not line:
            raise ValueError("配对已断开或过期，请在终端重新开启 pair。")
        data = json.loads(line)
        if "error" in data:
            raise ValueError(data["error"])
        return data

    async def exchange(text):
        writer.write(text.encode("ascii") + b"\n")
        await writer.drain()
        return await recv()

    async def pair(ctx):
        """应本人要求，在可信客户端显示终端配对表单。先在本机另开终端执行 pair，禁止在聊天收集配对码。"""
        nonlocal reader, writer, host
        if not forms(ctx):
            return {
                "paired": False,
                "notice": "客户端无交互表单，使用终端 decide 或网站。",
            }
        async with lock:
            disconnect()
            try:
                info = os.lstat(PAIR)
                if (
                    not stat.S_ISSOCK(info.st_mode)
                    or info.st_uid != os.getuid()
                    or info.st_mode & 0o077
                ):
                    raise ValueError("配对套接字权限异常。")
                reader, writer = await asyncio.open_unix_connection(
                    PAIR, limit=512 * 1024
                )
                hello = await recv()
                code = hello["compare"]
                quick = hello.get("quick") is True
                mode = (
                    "简化确认仅限新增本人工作记录和标记已读"
                    if quick
                    else "逐次核对编号"
                )
                if len(code) != 12 or not all(x in "0123456789abcdef" for x in code):
                    raise ValueError("配对异常。")
                answer = await asyncio.wait_for(
                    ctx.elicit(
                        f"仅配对当前客户端 · {mode} · {hello['origin']} · 本人 #{hello['memberId']}\n"
                        f"配对码 {code}，请本人输入终端后勾选。有效 15 分钟。禁止使用自动回答或转发到聊天。",
                        Pair,
                    ),
                    120,
                )
                if (
                    answer.action == "accept"
                    and answer.data.trusted
                    and (await exchange("paired")).get("paired") is True
                ):
                    host = ctx.session
                    return {
                        "paired": True,
                        "validSeconds": 900,
                        "quickActions": list(QUICK_ACTIONS) if quick else [],
                    }
                return {
                    "paired": False,
                    "formAction": answer.action,
                    "notice": "未完成配对。可在独立终端使用 decide，或使用网站确认。",
                }
            except (OSError, TimeoutError):
                raise ValueError(
                    "请在本人独立终端启动 pair，超时或不支持表单时使用终端确认。"
                ) from None
            finally:
                if host is None:
                    disconnect()

    async def decide(ctx, key):
        async with lock:
            if not forms(ctx) or host is not ctx.session or writer is None:
                return {
                    "paired": False,
                    "notice": "未执行。请先配对可信客户端，或本人改用终端和浏览器。",
                }
            success = False
            try:
                packet = await exchange(key)
                if key == "sync":
                    success = True
                    return packet["draft"]
                view = packet["view"]
                nonce = packet["nonce"]
                if len(nonce) != 32 or not all(x in "0123456789abcdef" for x in nonce):
                    raise ValueError("确认请求无效。")
                if (
                    (key == "upload") != (view["action"] == "upload")
                    or key.startswith("cleanup:") != (view["action"] == "cleanup")
                    or (
                        key != "upload"
                        and view["operationId"] != key.removeprefix("cleanup:")
                    )
                ):
                    raise ValueError("操作不匹配。")
                message = display(view)
                if len(message) > 9900:
                    await exchange(nonce + " cancel")
                    success = True
                    return {
                        "notice": "完整内容较长，未执行。请在独立终端或浏览器核对。"
                    }
                quick = packet.get("quick") is True and view["action"] in QUICK_ACTIONS
                if not quick:
                    message += (
                        "\n请核对以上内容。操作编号末 6 位为 "
                        + view["operationId"][-6:]
                        + "，请本人填写后勾选。取消会保留业务草稿。"
                    )
                form = QuickDecision if quick else Decision
                try:
                    answer = await asyncio.wait_for(ctx.elicit(message, form), 120)
                except ValidationError:
                    # The host may omit a field entirely. Cancel this nonce and
                    # keep the pairing usable without exposing any typed values.
                    choice, issue = (
                        "cancel",
                        ("invalid_form", "客户端返回的表单字段缺失或格式无效。"),
                    )
                else:
                    choice, issue = form_decision(
                        answer, view["operationId"], quick=quick
                    )
                response = await exchange(nonce + " " + choice)
                if issue and response.get("cancelled") is True:
                    if key != "upload" and not key.startswith("cleanup:"):
                        response["operationId"] = key
                        response["next"] = (
                            "先查原回执。若仍待确认，本人可在终端用 decide 核对同一草稿，无需重新生成。"
                        )
                    response["reason"] = issue[0]
                    response["notice"] = issue[1] + (
                        "未上传。" if key == "upload" else "未执行，请查询原回执。"
                    )
                success = True
                return response
            except (OSError, TimeoutError):
                raise ValueError(
                    "确认通道超时。请查原操作回执或未关联附件，不要重复发送。"
                ) from None
            finally:
                if not success:
                    disconnect()

    def output(result):
        return {"source": "本人任务操作", "result": result}

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
    async def pair_confirmation_client(ctx: Context) -> dict[str, object]:
        """应本人要求显示可信客户端配对表单。先在本机另开终端执行 pair，禁止在聊天收集配对码。"""
        return output(await pair(ctx))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True))
    async def request_task_confirmation(
        operation_id: Key, ctx: Context
    ) -> dict[str, object]:
        """仅经明确要求，为指定草稿显示本人决策表单。取消保留草稿，拒绝作废。仅 done 表示已执行。"""
        return output(await decide(ctx, operation_id))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
    async def request_attachment_upload(ctx: Context) -> dict[str, object]:
        """请求本人在配对终端选择文件，再在可信表单核对文件摘要。无法指定路径。上传成功后另行预览和确认关联。"""
        return output(await decide(ctx, "upload"))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True))
    async def request_attachment_cleanup(
        file_id: Key, ctx: Context
    ) -> dict[str, object]:
        """本人明确要求后核对并清理一份未关联附件，已绑定的文件不可删除。"""
        return output(await decide(ctx, "cleanup:" + file_id))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
    async def request_henu_sync(ctx: Context) -> dict[str, object]:
        """本人明确要求后，在已配对终端提示教务登录，只创建整表草稿。禁止在聊天中收集凭据。"""
        return output(await decide(ctx, "sync"))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    async def wait_operation_result(
        operation_id: Key, seconds: Annotated[int, Field(ge=0, le=20)] = 10
    ) -> dict[str, object]:
        """限时查询本会话回执，不阻塞其他终端操作。pending 时不要重新创建。"""
        return output(await asyncio.to_thread(wait_result, call, operation_id, seconds))


def wait_result(call, key, seconds):
    end = time.monotonic() + seconds
    while True:
        reply = call("get_operation_status", {"operation_id": key})
        if "error" in reply:
            raise ValueError(reply["error"])
        data = reply["data"]
        if data["state"] != "pending" or time.monotonic() >= end:
            return data
        time.sleep(min(1.5, max(0, end - time.monotonic())))
