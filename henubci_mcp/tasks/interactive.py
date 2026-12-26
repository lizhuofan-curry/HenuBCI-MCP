"""Host-only MCP elicitation. No call accepts decisions, files, credentials or tickets."""

import asyncio
import json
import os
import stat
import secrets
import time
from typing import Annotated

from mcp.server.fastmcp import Context
from mcp.shared.exceptions import McpError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .approval import INLINE_ACTIONS, LABELS, PAIR, QUICK_ACTIONS, UUID, display, grouped_code
from .operations import Key

INTERACTIVE = (
    "get_confirmation_status",
    "disconnect_confirmation_client",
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
    trusted: bool = Field(description="我已完成独立核对，仅信任本次连接，业务操作由本人逐项决定")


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


def inline_form(view, *, allow_create=True):
    """Bind even a delayed host selection to one particular rendering."""
    token = view["operationId"][-6:] + " · " + secrets.token_hex(4)
    choices = (
        "暂不处理，保留草稿",
        f"确认{LABELS[view['action']]} · {token}",
        f"拒绝此草稿 · {token}",
    )

    class InlineDecision(HostForm):
        model_config = ConfigDict(strict=True, extra="forbid")
        decision: str = Field(
            title="本人决定",
            description="核对操作内容后选择。只有明确选择确认或拒绝才会改变状态。",
            json_schema_extra={"enum": list(choices if allow_create else choices[::2])},
        )

    def interpret(answer):
        if answer.action != "accept":
            return "cancel", ("form_cancelled",
                              "客户端没有返回任务决定，草稿保留。允许调用工具不会执行任务。")
        if answer.data.decision == choices[0]:
            return "cancel", ("form_cancelled", "已选择暂不处理，保留草稿。")
        if allow_create and answer.data.decision == choices[1]:
            return "accept", None
        if answer.data.decision == choices[2]:
            return "decline", None
        return "cancel", ("invalid_form", "选项不属于本次表单，保留草稿。")

    return InlineDecision, interpret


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


def handoff(reason, notice, key=None):
    """Only operation IDs can be continued through decide. Never expose form data."""
    result = {"reason": reason, "notice": notice}
    if key and UUID.fullmatch(key):
        result.update(
            operationId=key,
            next="先用 get_operation_status 查询原编号。仅 pending 时由本人在独立终端核对，"
                 "或使用原网站确认页。不要重新创建或代为执行。",
            terminal={"review": f"./launchers/henubci.command decide {key}",
                      "reject": f"./launchers/henubci.command decline {key}"},
        )
    return result


def register_interactive(mcp, call, visible=None, *, pair_path=None):
    def expose(**options):
        def register(fn):
            if visible is None or fn.__name__ in visible:
                return mcp.tool(**options)(fn)
            return fn
        return register

    lock = asyncio.Lock()
    reader = writer = host = None
    paired_until = 0.0
    grants = {}

    def disconnect():
        nonlocal reader, writer, host, paired_until, grants
        grants = {}
        paired_until = 0.0
        if writer:
            writer.close()
        reader = writer = host = None

    def active():
        return (host is not None and paired_until > time.monotonic()
                and not reader.at_eof() and not writer.is_closing())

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
        """应本人要求，在可信客户端显示终端配对表单。远程通道先在控制中心点击对话配对，本地通道使用 pair。禁止在聊天收集配对码。"""
        nonlocal reader, writer, host, paired_until, grants
        if not forms(ctx):
            return {
                "paired": False,
                "reason": "form_unavailable",
                "notice": "客户端无交互表单，无需反复配对。请本人在独立终端或网站确认。",
            }
        async with lock:
            remaining = paired_until - time.monotonic()
            if active():
                if ctx.session is not host:
                    return {"paired": False, "reason": "other_session"}
                return {**grants, "reused": True, "validSeconds": int(remaining)}
            disconnect()
            try:
                try:
                    info = os.lstat(pair_path or PAIR)
                except FileNotFoundError:
                    return {"paired": False, "reason": "pair_not_started",
                            "notice": "请先在控制中心开启对话配对，或在本地任务模式启动 pair。"}
                if (
                    not stat.S_ISSOCK(info.st_mode)
                    or info.st_uid != os.getuid()
                    or info.st_mode & 0o077
                ):
                    raise ValueError("配对套接字权限异常。")
                reader, writer = await asyncio.open_unix_connection(
                    pair_path or PAIR, limit=512 * 1024
                )
                hello = await recv()
                if pair_path and hello.get("match") is not True:
                    raise ValueError("需要本机独立窗口配对。")
                code = hello["compare"]
                quick = hello.get("quick") is True
                mode = (
                    "简化确认仅限新增本人工作记录和标记已读"
                    if quick
                    else "逐次核对编号"
                )
                inline = hello.get("inline") is True
                if inline:
                    mode = "布置、分工、提交、验收使用对话内单选，其余操作逐次核对编号"
                grouped = grouped_code(code)
                if hello.get("match") is True:
                    if quick or not inline:
                        raise ValueError("配对模式无效。")
                    mode = "布置、分工、提交、验收使用对话内单选，仅这四项"
                    instruction = (f"双窗口核对   {grouped}\n"
                                   "请先在本机独立窗口核对相同的站点、账号和三组字符，再勾选。"
                                   "看不到独立窗口或内容不同请取消。")
                else:
                    instruction = f"配对码 {code}，请本人输入终端后勾选。"
                answer = await asyncio.wait_for(
                    ctx.elicit(
                        f"仅配对当前客户端 · {mode} · {hello['origin']} · 本人 #{hello['memberId']}\n"
                        f"{instruction}有效 15 分钟。禁止使用自动回答或转发到聊天。",
                        Pair,
                    ),
                    120,
                )
                if (
                    answer.action == "accept"
                    and getattr(answer.data, "trusted", None) is True
                    and (await exchange("paired")).get("paired") is True
                ):
                    host = ctx.session
                    paired_until = time.monotonic() + 900
                    grants = {
                        "paired": True,
                        "validSeconds": 900,
                        "inlineActions": list(INLINE_ACTIONS) if inline else [],
                        "quickActions": list(QUICK_ACTIONS) if quick else [],
                        "inlineOnly": hello.get("match") is True,
                    }
                    return dict(grants)
                return {
                    "paired": False,
                    "formAction": answer.action,
                    "reason": "pair_incomplete",
                    "notice": "未完成配对。客户端可能取消了表单，不能据此判断本人拒绝了业务。"
                              "请本人改用独立终端或网站核对原操作。",
                }
            except (McpError, ValueError, KeyError, TypeError, TimeoutError, OSError):
                return {"paired": False, "reason": "pair_interrupted",
                        "notice": "配对未完成，未授予信任。请改用独立终端或网站。"}
            finally:
                if host is None:
                    disconnect()

    async def decide(ctx, key):
        async with lock:
            if not forms(ctx):
                return {"paired": False, **handoff("form_unavailable",
                        "客户端无交互表单，本次未执行。请本人使用独立终端或网站，勿重复配对。", key)}
            if host is not ctx.session or not active():
                if host is ctx.session:
                    disconnect()
                return {"paired": False, **handoff("not_paired",
                        "本会话未配对，本次未执行。请本人在独立终端或网站核对。", key)}
            success = False
            try:
                packet = await exchange(key)
                if packet.get("unsupported") is True:
                    success = True
                    return handoff("outside_pair_scope", "仅能核对布置、分工、提交与验收，未执行。", key)
                if key == "sync":
                    success = True
                    return packet["draft"]
                view = packet["view"]
                if pair_path and (packet.get("inline") is not True or view.get("action") not in INLINE_ACTIONS):
                    raise ValueError("此操作不在对话确认范围内。")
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
                    return handoff("preview_too_long", "完整内容较长，未执行。请在独立终端或浏览器核对。", key)
                quick = packet.get("quick") is True and view["action"] in QUICK_ACTIONS
                interpret = None
                if packet.get("inline") is True and UUID.fullmatch(key) and view["action"] in INLINE_ACTIONS:
                    form, interpret = inline_form(view)
                    message += "\n请在下方选择本次决定。表单最多等待 120 秒，关闭、超时或取消填写均不提交决定。以原操作回执为准。"
                elif not quick:
                    form = Decision
                    message += (
                        "\n请核对以上内容。操作编号末 6 位为 "
                        + view["operationId"][-6:]
                        + "，请本人填写后勾选。取消会保留业务草稿。"
                    )
                else:
                    form = QuickDecision
                try:
                    deadline = time.monotonic() + 120
                    answer = await asyncio.wait_for(ctx.elicit(message, form), 120)
                    if deadline <= time.monotonic() < paired_until:
                        raise TimeoutError
                except (McpError, TimeoutError) as error:
                    # No approval was submitted. Invalidate this challenge before
                    # handing off and keep a transport failure distinct from decline.
                    await exchange(nonce + " cancel")
                    if isinstance(error, TimeoutError):
                        return {"paired": False, **handoff("form_timeout",
                                "表单等待超时，本次未提交决定。请查原操作回执，不要重新创建。", key)}
                    return {"paired": False, **handoff("form_interrupted",
                            "客户端表单中断，本次未执行。请本人在独立终端或网站核对。", key)}
                except ValidationError:
                    # The host may omit a field entirely. Cancel this nonce and
                    # keep the pairing usable without exposing any typed values.
                    choice, issue = (
                        "cancel",
                        ("invalid_form", "客户端返回的表单字段缺失或格式无效。"),
                    )
                else:
                    choice, issue = interpret(answer) if interpret else form_decision(
                        answer, view["operationId"], quick=quick
                    )
                if time.monotonic() >= paired_until:
                    return {"paired": False, **handoff("pair_expired", "配对到期，未提交决定。", key)}
                response = await exchange(nonce + " " + choice)
                if UUID.fullmatch(key):
                    receipt = response.get("receipt")
                    valid = (response.get("cancelled") is True and receipt is None if choice == "cancel"
                             else not response.get("cancelled") and isinstance(receipt, dict)
                             and receipt.get("operationId") == key
                             and receipt.get("state") == ("done" if choice == "accept" else "declined"))
                    if not valid:
                        return {"paired": False, **handoff("unverified_receipt",
                                "回执与原操作或决定不匹配，执行状态未知。请按原编号回查。", key)}
                if issue and response.get("cancelled") is True:
                    response.update(handoff(issue[0], issue[1] + (
                        "未上传。" if key == "upload" else "未执行，请查询原回执。"
                    ), key))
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
        if pair_path and "terminal" in result:
            result.pop("terminal")
            result["next"] = "请在原业务连接查询原编号回执，不自动重试或重新创建。"
        return {"source": "本人任务操作", "result": result}

    @expose(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False))
    async def get_confirmation_status(ctx: Context) -> dict[str, object]:
        """只读当前连接的原生表单能力、剩余配对时间和范围。不含账号或配对码，不发起配对。"""
        paired = host is ctx.session and active()
        info = dict(formSupported=forms(ctx), paired=paired, busy=lock.locked())
        if paired:
            info.update(grants, validSeconds=max(0, int(paired_until-time.monotonic())))
        return output(info)

    @expose(annotations=ToolAnnotations(readOnlyHint=False, idempotentHint=False, destructiveHint=False, openWorldHint=False))
    async def disconnect_confirmation_client(ctx: Context) -> dict[str, object]:
        """仅本人要求时解除当前 AI 连接的配对，不退出查询登录，不改变草稿。操作中请关闭表单后再解除。"""
        if lock.locked():
            return output({"disconnected": False, "reason": "busy"})
        if host is None or host is not ctx.session:
            return output({"disconnected": False, "reason": "not_paired"})
        disconnect()
        return output({"disconnected": True, "paired": False})

    @expose(annotations=ToolAnnotations(readOnlyHint=False, idempotentHint=False, destructiveHint=False))
    async def pair_confirmation_client(ctx: Context) -> dict[str, object]:
        """应本人要求显示可信客户端配对表单。远程通道先在控制中心点击对话配对，本地通道使用 pair。禁止在聊天收集配对码。"""
        return output(await pair(ctx))

    @expose(annotations=ToolAnnotations(readOnlyHint=False, idempotentHint=False, destructiveHint=True))
    async def request_task_confirmation(
        operation_id: Key, ctx: Context
    ) -> dict[str, object]:
        """仅经明确要求，为指定草稿显示本人决策表单。取消保留草稿，拒绝作废。仅 done 表示已执行。"""
        return output(await decide(ctx, operation_id))

    @expose(annotations=ToolAnnotations(readOnlyHint=False, idempotentHint=False, destructiveHint=False))
    async def request_attachment_upload(ctx: Context) -> dict[str, object]:
        """请求本人在配对终端选择文件，再在可信表单核对文件摘要。无法指定路径。上传成功后另行预览和确认关联。"""
        return output(await decide(ctx, "upload"))

    @expose(annotations=ToolAnnotations(readOnlyHint=False, idempotentHint=False, destructiveHint=True))
    async def request_attachment_cleanup(
        file_id: Key, ctx: Context
    ) -> dict[str, object]:
        """本人明确要求后核对并清理一份未关联附件，已绑定的文件不可删除。"""
        return output(await decide(ctx, "cleanup:" + file_id))

    @expose(annotations=ToolAnnotations(readOnlyHint=False, idempotentHint=False, destructiveHint=False))
    async def request_henu_sync(ctx: Context) -> dict[str, object]:
        """本人明确要求后，在已配对终端提示教务登录，只创建整表草稿。禁止在聊天中收集凭据。"""
        return output(await decide(ctx, "sync"))

    @expose(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True))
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
        if data["state"] != "pending":
            return data
        if time.monotonic() >= end:
            return {**data, "waitTimedOut": True, "notice": "⏳ 本次等待结束，草稿仍待确认。请查原回执，勿重复创建。"}
        time.sleep(min(1.5, max(0, end - time.monotonic())))
