"""Stand-alone card sandbox. No login, business bridge, network or file storage."""

import asyncio
import sqlite3
from uuid import uuid4

from mcp.server.fastmcp import FastMCP, Context
from mcp.shared.exceptions import McpError
from pydantic import ValidationError

from henubci_mcp.tasks.interactive import forms, inline_form


def make_demo():
    server = FastMCP("HenuBCI · 本机表单演示", log_level="ERROR",
                     instructions="仅本机模拟。每次演示须由本人明确提出。禁止自动回答或重试。")
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE demo (id TEXT PRIMARY KEY, state TEXT NOT NULL)")
    lock = asyncio.Lock()

    def summary():
        rows = dict(db.execute("SELECT state,COUNT(*) FROM demo GROUP BY state"))
        return {"source": "仅本机模拟，退出即清空", "created": rows.get("done", 0),
                "declined": rows.get("declined", 0), "pending": rows.get("pending", 0)}

    @server.tool()
    async def demo_inline_card(ctx: Context) -> dict[str, object]:
        """本人要求时展示一份本机模拟布置表单。没有账号、外部写入或通知。"""
        if not forms(ctx):
            return {**summary(), "reason": "form_unavailable"}
        if lock.locked():
            return {**summary(), "reason": "busy"}
        async with lock:
            key = str(uuid4())
            db.execute("INSERT INTO demo VALUES (?, 'pending')", (key,))
            form, interpret = inline_form({"operationId": key, "action": "create"})
            text = (
                "【本机模拟】布置任务 · 仅当前进程内存\n"
                f"编号 {key} · 关闭演示即清空\n"
                "标题「模拟周报」 · 仅模拟本人 · 无附件 · 无截止时间 · 不发通知。\n"
                "选择确认会新增 1 条模拟任务，拒绝作废，关闭或暂不处理则保留草稿。"
            )
            try:
                choice, issue = interpret(await asyncio.wait_for(ctx.elicit(text, form), 110))
            except (TimeoutError, McpError, ValidationError, OSError):
                choice, issue = "cancel", ("form_interrupted", "")
            state = {"accept": "done", "decline": "declined", "cancel": "pending"}[choice]
            db.execute("UPDATE demo SET state=? WHERE id=? AND state='pending'", (state, key))
            return {**summary(), "state": state, "reason": issue[0] if issue else None}

    @server.tool()
    async def demo_inline_result() -> dict[str, object]:
        """查询当前模拟连接中的创建、拒绝和保留数量。"""
        return summary()

    return server


if __name__ == "__main__":
    make_demo().run(transport="stdio")
