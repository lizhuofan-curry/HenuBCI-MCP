"""Local only. One count per Beijing day, tool, outcome and rounded millisecond."""

from datetime import datetime, timezone, timedelta
from functools import wraps
import os
from pathlib import Path
import sqlite3
from time import perf_counter_ns

ZONE = timezone(timedelta(hours=8))
DB = Path(__file__).resolve().parents[2] / "private" / "tool-usage.sqlite3"


def record(tool, success, ms, version="unknown", category="other"):
    if os.environ.get("HENUBCI_MCP_STATS") == "0":
        return
    stamp = datetime.now(ZONE)
    today = stamp.date()
    DB.parent.mkdir(mode=0o700, exist_ok=True)
    db = sqlite3.connect(DB, timeout=0.015)
    try:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS counts(
                day TEXT, tool TEXT, ok INTEGER, ms INTEGER, n INTEGER,
                PRIMARY KEY(day,tool,ok,ms)) WITHOUT ROWID""")
            db.execute("DELETE FROM counts WHERE day < ?", ((today - timedelta(days=89)).isoformat(),))
            db.execute(
                """INSERT INTO counts VALUES (?,?,?,?,1)
                ON CONFLICT(day,tool,ok,ms) DO UPDATE SET n=n+1""",
                (today.isoformat(), tool, int(success), ms),
            )
            db.execute("""CREATE TABLE IF NOT EXISTS details(
                day TEXT, hour INTEGER, tool TEXT, version TEXT, category TEXT, ms INTEGER, n INTEGER,
                PRIMARY KEY(day,hour,tool,version,category,ms)) WITHOUT ROWID""")
            db.execute("DELETE FROM details WHERE day < ?", ((today - timedelta(days=89)).isoformat(),))
            db.execute(
                """INSERT INTO details VALUES (?,?,?,?,?,?,1)
                ON CONFLICT(day,hour,tool,version,category,ms) DO UPDATE SET n=n+1""",
                (today.isoformat(), stamp.hour, tool, version, category, ms),
            )
    finally:
        db.close()


def reason(exc):
    if isinstance(exc, TimeoutError) or getattr(exc, "metric", None) == "timeout":
        return "timeout"
    if getattr(exc, "metric", None) == "disconnected" or isinstance(exc, ConnectionError):
        return "disconnected"
    if isinstance(exc, ValueError) and exc.args and isinstance(exc.args[0], str):
        for prefix, code in [
            ("登录已过期", "expired"),
            ("当前身份无权", "denied"),
            ("网络请求失败", "network"),
            ("本地文件操作失败", "file"),
            ("参数或返回格式异常", "invalid"),
        ]:
            if exc.args[0].startswith(prefix):
                return code
    return "other"


def timed(tool, fn, version="unknown"):
    @wraps(fn)
    def measure(**kwargs):
        start = perf_counter_ns()
        ok, category = False, "other"
        try:
            result = fn(**kwargs)
            ok, category = True, "ok"
            if tool in ("get_connection_status", "diagnose_connection") and isinstance(result, dict):
                status = result.get("result")
                if isinstance(status, dict):
                    bridge = status.get("bridge", status)
                    if isinstance(bridge, dict) and bridge.get("connected") is False:
                        category = "diagnostic"
            return result
        except Exception as exc:
            category = reason(exc)
            raise
        finally:
            elapsed = (perf_counter_ns() - start + 500000) // 1000000
            try:
                record(tool, ok, elapsed, version, category)
            except Exception:
                # Metrics must never change the result or write to MCP stdout.
                pass

    return measure
