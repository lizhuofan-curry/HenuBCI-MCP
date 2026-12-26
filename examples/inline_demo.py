"""Stand-alone card sandbox. No login, business bridge, network or file storage."""

import asyncio
from pathlib import Path
import sqlite3
import sys
import time
from uuid import uuid4

ROOT = str(Path(__file__).resolve().parents[1])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from mcp.server.fastmcp import FastMCP, Context
from mcp.types import ToolAnnotations
from mcp.shared.exceptions import McpError
from pydantic import ValidationError

from henubci_mcp.tasks.interactive import forms, inline_form


def make_demo(*, wait_seconds: int = 110, negative_only: bool = False):
    if type(wait_seconds) is not int or not 1 <= wait_seconds <= 300:
        raise ValueError("模拟表单等待时间必须为 1 到 300 秒")
    server = FastMCP("HenuBCI · 本机表单演示", log_level="ERROR",
                     instructions="仅本机模拟。每次演示须由本人明确提出。禁止自动回答或重试。")
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE demo (id TEXT PRIMARY KEY, state TEXT NOT NULL, reason TEXT)")
    lock = asyncio.Lock()

    def summary():
        rows = dict(db.execute("SELECT state,COUNT(*) FROM demo GROUP BY state"))
        return {"source": "仅本机模拟，退出即清空", "created": rows.get("done", 0),
                "declined": rows.get("declined", 0), "pending": rows.get("pending", 0)}

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False))
    async def demo_inline_card(ctx: Context) -> dict[str, object]:
        """本人要求时展示一份本机模拟布置表单。没有账号、外部写入或通知。"""
        if not forms(ctx):
            return {**summary(), "reason": "form_unavailable"}
        if lock.locked():
            return {**summary(), "reason": "busy"}
        async with lock:
            seconds, label = wait_seconds, "模拟周报"
            if negative_only:
                index = db.execute("SELECT COUNT(*) FROM demo").fetchone()[0]
                cases = ("A · 请选「拒绝此草稿」", "B · 请选「暂不处理」", "C · 请勿操作，等待超时")
                if index >= len(cases):
                    return {**summary(), "reason": "series_finished"}
                label = "禁止创建 · " + cases[index]
                if index == 2:
                    seconds = min(seconds, 15)
            key = str(uuid4())
            db.execute("INSERT INTO demo VALUES (?, 'pending', 'waiting')", (key,))
            form, interpret = inline_form({"operationId": key, "action": "create"}, allow_create=not negative_only)
            text = (
                "【本机模拟】布置任务 · 仅当前进程内存\n"
                f"编号 {key} · 关闭演示即清空\n"
                f"标题「{label}」 · 仅模拟本人 · 无附件 · 无截止时间 · 不发通知。\n"
                f"本次最多等待 {seconds} 秒，超时后选择无效。请以本次回查为准。\n"
                + ("本轮没有创建选项。拒绝作废，暂不处理则保留。" if negative_only else
                   "选择确认会新增 1 条模拟任务，拒绝作废，关闭或暂不处理则保留草稿。")
            )
            deadline = time.monotonic() + seconds
            try:
                answer = await asyncio.wait_for(ctx.elicit(text, form), seconds)
                if time.monotonic() >= deadline:
                    raise TimeoutError
                choice, issue = interpret(answer)
            except asyncio.CancelledError:
                db.execute("UPDATE demo SET reason='form_interrupted' WHERE id=?", (key,))
                raise
            except TimeoutError:
                choice, issue = "cancel", ("form_timeout", "表单等待超时。保留模拟草稿，未执行，请勿自动重试。")
            except (McpError, ValidationError, OSError):
                choice, issue = "cancel", ("form_interrupted", "")
            state = {"accept": "done", "decline": "declined", "cancel": "pending"}[choice]
            last_reason = issue[0] if issue else None
            db.execute("UPDATE demo SET state=?,reason=? WHERE id=?", (state, last_reason, key))
            return {**summary(), "operationId": key, "state": state, "reason": last_reason,
                    **({"message": issue[1]} if issue and issue[1] else {})}

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True))
    async def demo_inline_result() -> dict[str, object]:
        """查询当前模拟连接的累计数量和最近十份回执。按原 operationId 核对，禁止重建。"""
        records = [dict(operationId=k, state=s, reason=r) for k,s,r in
                   db.execute("SELECT id,state,reason FROM demo ORDER BY rowid DESC LIMIT 10")]
        return {**summary(), "receipts": records,
                "lastReason": records[0]["reason"] if records else None}

    return server


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="仅本机模拟的对话确认卡")
    parser.add_argument("--wait-seconds", type=int, default=110,
                        help="模拟表单等待秒数，范围 1 到 300，默认 110")
    parser.add_argument("--negative-only",action="store_true",help="仅测试拒绝、取消和超时，禁止创建")
    args = parser.parse_args()
    if not 1 <= args.wait_seconds <= 300:
        parser.error("--wait-seconds 必须为 1 到 300 秒")
    make_demo(wait_seconds=args.wait_seconds, negative_only=args.negative_only).run(transport="stdio")
