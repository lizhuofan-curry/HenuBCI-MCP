"""Opt-in local ACP adapter. Only editor-originated slash commands reach HenuBCI."""

import argparse
import asyncio
import json
import os
from pathlib import Path
import shutil
import sys
from uuid import uuid4

from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client

from henubci_mcp.tasks.approval import UUID

PAIR = "/henubci-pair"
REVIEW = "/henubci-review"
STATUS = "/henubci-status"
LEAVE = "/henubci-disconnect"
PREFIX = "henubci-private-"
CANCEL = types.ElicitResult(action="cancel")


def emit(message):
    print(json.dumps(message, ensure_ascii=False, separators=(",", ":")), flush=True)


class Router:
    """The editor owns the UI. Never forward our private replies to the agent."""

    def __init__(self, demo=False):
        self.demo = demo
        self.forms = False
        self.sessions = set()
        self.pending = {}
        self.owner = self.active = self.waiting = self.key = None
        self.client = None

    def agent_message(self, obj):
        rid = obj.get("id")
        if self.forms and obj.get("method") == "session/update":
            update = obj["params"]["update"]
            if update.get("sessionUpdate") == "available_commands_update":
                commands = update["availableCommands"]
                names = {c["name"] for c in commands}
                options = (
                    (PAIR[1:], "HenuBCI · 本人配对当前会话"),
                    (REVIEW[1:], "HenuBCI · 核对一份已有草稿"),
                    (STATUS[1:], "HenuBCI · 查看本会话配对"),
                    (LEAVE[1:], "HenuBCI · 断开本会话配对"),
                )
                if self.demo:
                    options = (("henubci-test", "HenuBCI · 本机模拟确认卡"),)
                for name, description in options:
                    if name not in names:
                        command = {"name": name, "description": description}
                        if name == REVIEW[1:]:
                            command["input"] = {"hint": "完整操作编号"}
                        commands.append(command)
        if "method" in obj:
            if isinstance(rid, str) and rid.startswith(PREFIX):
                raise ValueError("Reserved request id")
        elif rid in self.pending:
            method, sid = self.pending.pop(rid)
            if "result" in obj:
                if method == "session/new":
                    sid = obj["result"].get("sessionId")
                if isinstance(sid, str) and sid:
                    self.sessions.add(sid)
        emit(obj)

    async def form(self, context, params):
        session = self.owner
        if not self.active or not session or self.waiting or not self.forms:
            return CANCEL
        schema = getattr(params, "requestedSchema", None)
        field = "decision" if self.key or self.demo else "trusted"
        if not isinstance(schema, dict) or set(schema.get("properties", {})) != {field}:
            return CANCEL
        if self.demo:
            if not params.message.startswith("【本机模拟】布置任务"):
                return CANCEL
        elif self.key:
            if not params.message.partition("\n")[2].startswith("编号 " + self.key + " · "):
                return CANCEL
        elif not params.message.startswith("仅配对当前客户端 · 布置、分工、提交、验收使用对话内单选"):
            return CANCEL
        rid = PREFIX + uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self.waiting = (rid, future)
        emit({"jsonrpc": "2.0", "method": "elicitation/create", "id": rid, "params": {
            "sessionId": session, "mode": "form", "message": params.message,
            "requestedSchema": schema,
        }})
        try:
            result = await asyncio.wait_for(future, 105)
            if not isinstance(result, dict) or result.get("action") != "accept":
                return CANCEL
            content = result.get("content")
            if not isinstance(content, dict) or set(content) != {field}:
                return CANCEL
            if field == "trusted":
                if content[field] is not True:
                    return CANCEL
            elif content[field] not in schema["properties"][field].get("enum", []):
                return CANCEL
            return types.ElicitResult(action="accept", content=content)
        except TimeoutError:
            return CANCEL
        finally:
            self.waiting = None

    @staticmethod
    def finish(sid, rid, text):
        emit({"jsonrpc": "2.0", "method": "session/update", "params": {
            "sessionId": sid, "update": {"sessionUpdate": "agent_message_chunk",
                                        "content": {"type": "text", "text": text}}}})
        emit({"jsonrpc": "2.0", "id": rid, "result": {"stopReason": "end_turn"}})

    async def channel(self, sid, rid, text):
        message = "未核实配对状态，请在本会话重新查询。"
        name = "get_confirmation_status" if text == STATUS else "disconnect_confirmation_client"
        try:
            result = await asyncio.wait_for(self.client.call_tool(name, {}), 10)
            if result.isError:
                return
            info = result.structuredContent["result"]
            if info.get("disconnected") is True or info.get("reason") == "not_paired":
                self.owner = None
                message = "本对话已断开配对。未更改草稿。"
            elif info.get("paired") is True and type(info.get("validSeconds")) is int:
                message = f"本对话已配对，剩余 {info['validSeconds']} 秒。"
            elif info.get("paired") is False and not info.get("busy"):
                self.owner = None
                message = "本对话未配对或已过期。"
        except (Exception, asyncio.CancelledError):
            pass
        finally:
            self.active = None
            self.finish(sid, rid, message)

    async def command(self, sid, rid, key):
        self.owner, self.key = sid, key
        text = "未取得有效回执，请查询原编号，不要重复发起。"
        try:
            if self.demo:
                reply = await self.client.call_tool("demo_inline_card", {})
                data = reply.structuredContent
                text = f"【本机模拟】{data['state']} · 创建 {data['created']} · 拒绝 {data['declined']} · 保留 {data['pending']}"
                return
            name = "request_task_confirmation" if key else "pair_confirmation_client"
            result = await asyncio.wait_for(
                self.client.call_tool(name, {"operation_id": key} if key else {}), 130
            )
            if not result.isError:
                data = result.structuredContent["result"]
                if key is None:
                    if data.get("paired") and data.get("inlineActions"):
                        text = "已配对本对话。用 /henubci-review 加空格和原操作编号核对草稿。"
                    else:
                        self.owner = None
                        text = "未完成配对。请检查独立登录和当前编辑器的表单支持。"
                else:
                    receipt = data.get("receipt", {})
                    if receipt.get("operationId") == key and receipt.get("state") in ("done", "declined"):
                        text = f"HenuBCI · {key} · 原回执 {receipt['state']}"
                    elif data.get("cancelled"):
                        text = "没有提交决定，请查原操作状态。"
                    elif data.get("paired") is False:
                        self.owner = None
                        text = "配对不可用，请先查原操作状态。"
        except (Exception, asyncio.CancelledError):
            # Never include raw transport exceptions or form content in the transcript.
            # Keep ownership until the channel is checked or explicitly closed.
            pass
        finally:
            self.active = self.key = None
            self.finish(sid, rid, text)

    def clear_cancelled(self, task):
        if self.active is task:
            self.active = self.key = None

    def editor_message(self, obj):
        method, rid = obj.get("method"), obj.get("id")
        if isinstance(rid, str) and rid.startswith(PREFIX):
            if not method and self.waiting and rid == self.waiting[0]:
                future = self.waiting[1]
                if not future.done():
                    future.set_result(obj.get("result") if "error" not in obj else None)
            return True
        params = obj.get("params") or {}
        if not isinstance(params, dict):
            return False
        sid = params.get("sessionId")
        if method == "initialize":
            if self.owner or self.sessions:
                raise ValueError("Initialize once per ACP connection")
            caps = params.get("clientCapabilities", {}).get("elicitation") or {}
            self.forms = isinstance(caps.get("form"), dict)
        if method in ("session/new", "session/load", "session/resume") and rid is not None:
            self.pending[rid] = (method, sid)
        if method == "session/cancel" and self.active and sid == self.owner:
            if self.waiting:
                future = self.waiting[1]
                if not future.done():
                    future.set_result(None)
            else:
                self.active.cancel()
            return True
        if method != "session/prompt":
            return False
        blocks = params.get("prompt", [])
        if not any(b.get("type") == "text" and b.get("text","").strip().startswith(
                (PAIR, REVIEW, LEAVE, STATUS, "/henubci-test")) for b in blocks):
            return False
        text = blocks[0].get("text","").strip() if len(blocks) == 1 else ""
        key = text.removeprefix(REVIEW + " ") if text.startswith(REVIEW + " ") else None
        if rid is None:
            return True
        if not self.forms or sid not in self.sessions:
            self.finish(sid, rid, "当前会话没有声明 ACP 表单支持，未发起确认。")
        elif self.active or self.owner not in (None, sid):
            self.finish(sid, rid, "确认通道正由其他请求或会话使用。")
        elif self.demo:
            if text != "/henubci-test":
                self.finish(sid, rid, "演示连接只能使用 /henubci-test。")
            else:
                self.owner = sid
                self.active = asyncio.create_task(self.command(sid, rid, None))
                self.active.add_done_callback(self.clear_cancelled)
        elif text in (STATUS, LEAVE):
            if self.owner != sid:
                self.finish(sid, rid, "本对话未配对。")
            else:
                self.active = asyncio.create_task(self.channel(sid, rid, text))
                self.active.add_done_callback(self.clear_cancelled)
        elif text != PAIR and (not key or not UUID.fullmatch(key)):
            self.finish(sid, rid, "请单独发送 /henubci-review 和完整操作编号。")
        elif key and not self.owner:
            self.finish(sid, rid, "请先在本对话配对。")
        else:
            self.owner = sid
            self.active = asyncio.create_task(self.command(sid, rid, key))
            self.active.add_done_callback(self.clear_cancelled)
        return True


async def main():
    agy = shutil.which("agy")
    if not agy or not os.path.isabs(agy):
        raise SystemExit("未找到可信的 agy 可执行文件。")
    parser = argparse.ArgumentParser(allow_abbrev=False)
    entry = parser.add_mutually_exclusive_group()
    entry.add_argument("--demo", action="store_true")
    entry.add_argument("--cards", help="使用同名远程草稿通道")
    options = parser.parse_args()
    router = Router(demo=options.demo)
    root = Path(__file__).resolve().parents[1]
    args = [str(root / "examples" / "inline_demo.py")] if router.demo else [
        str(root / "server.py"), "--tasks", "--profile", "receipts"]
    if options.cards is not None:
        from henubci_mcp.tasks.card_bridge import directory
        directory(options.cards)
        args = ["-m", "henubci_mcp.portable", "--cards", options.cards]
    server = StdioServerParameters(command=sys.executable, args=["-B", *args], cwd=root)
    async with stdio_client(server) as streams, ClientSession(
        *streams, elicitation_callback=router.form
    ) as client:
        router.client = client
        await client.initialize()
        child = await asyncio.create_subprocess_exec(
            agy, "acp", "--disable-telemetry", stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, limit=16 * 1024 * 1024)
        inp = asyncio.StreamReader(limit=16 * 1024 * 1024)
        transport, _ = await asyncio.get_running_loop().connect_read_pipe(
            lambda: asyncio.StreamReaderProtocol(inp), sys.stdin.buffer)

        async def editor():
            while line := await inp.readline():
                if not router.editor_message(json.loads(line)):
                    child.stdin.write(line)
                    await child.stdin.drain()

        async def agent():
            while line := await child.stdout.readline():
                router.agent_message(json.loads(line))

        tasks = [asyncio.create_task(editor()), asyncio.create_task(agent())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            transport.close()
            if router.active:
                tasks.append(router.active)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            child.stdin.close()
            if child.returncode is None:
                child.terminate()
            try:
                await asyncio.wait_for(child.wait(), 5)
            except TimeoutError:
                child.kill()
                await child.wait()


if __name__ == "__main__":
    asyncio.run(main())
