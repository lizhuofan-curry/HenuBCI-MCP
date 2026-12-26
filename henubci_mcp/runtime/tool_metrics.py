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


def usage_report(catalog_tools=None, db_path=None, top_n=15):
    """Aggregate local SQLite call metrics into high/low/unused buckets (read-only)."""
    if catalog_tools is None:
        from henubci_mcp.runtime.catalog import known_tools
        known = set(known_tools())
    else:
        known = set(catalog_tools)

    path = Path(db_path) if db_path is not None else DB
    limit = max(int(top_n), 0)
    db_exists = path.is_file()
    rows = []

    if db_exists and path.stat().st_size > 0:
        conn = None
        try:
            conn = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True, timeout=0.05)
            rows = conn.execute(
                """SELECT tool,
                          SUM(n) AS calls,
                          SUM(CASE WHEN ok = 0 THEN n ELSE 0 END) AS errors,
                          SUM(ms * n) AS total_ms
                   FROM counts
                   GROUP BY tool"""
            ).fetchall()
        except sqlite3.Error:
            rows = []
        finally:
            if conn is not None:
                conn.close()

    called = []
    called_names = set()
    total_calls = 0
    total_errors = 0
    total_ms_all = 0

    for tool, calls, errors, total_ms in rows:
        calls = int(calls or 0)
        if calls <= 0:
            continue
        errors = int(errors or 0)
        total_ms = int(total_ms or 0)
        called_names.add(tool)
        total_calls += calls
        total_errors += errors
        total_ms_all += total_ms
        called.append({
            "tool": tool,
            "calls": calls,
            "errors": errors,
            "error_rate": round(errors / calls, 4),
            "avg_duration_ms": round(total_ms / calls, 2),
        })

    called.sort(key=lambda item: (-item["calls"], item["tool"]))
    high_frequency = called[:limit]
    low_frequency = called[limit:]
    unused = sorted(known - called_names)

    return {
        "db_path": str(path),
        "db_exists": db_exists,
        "top_n": limit,
        "summary": {
            "known_tools": len(known),
            "called_tools": len(called),
            "unused_tools": len(unused),
            "total_calls": total_calls,
            "total_errors": total_errors,
            "error_rate": round(total_errors / total_calls, 4) if total_calls else 0.0,
            "avg_duration_ms": round(total_ms_all / total_calls, 2) if total_calls else 0.0,
        },
        "high_frequency": high_frequency,
        "low_frequency": low_frequency,
        "unused": unused,
    }


def format_usage_report(report):
    """Render usage_report() output as a concise human-readable summary."""
    summary = report["summary"]
    lines = [
        f"本机工具调用统计 ({report['db_path']})",
        (
            f"已知工具: {summary['known_tools']} | 已调用: {summary['called_tools']} | "
            f"未调用: {summary['unused_tools']} | 总调用: {summary['total_calls']} | "
            f"总错误率: {summary['error_rate'] * 100:.1f}% | 平均耗时: {summary['avg_duration_ms']:.2f} ms"
        ),
    ]
    if summary["total_calls"] == 0:
        lines.append("尚无本地调用记录。")
    else:
        lines.append(f"\n高频工具 (Top {report['top_n']}):")
        if report["high_frequency"]:
            for item in report["high_frequency"]:
                lines.append(
                    f"  - {item['tool']}: {item['calls']} 次 | "
                    f"错误率 {item['error_rate'] * 100:.1f}% | 平均 {item['avg_duration_ms']:.2f} ms"
                )
        else:
            lines.append("  (无)")
        lines.append(f"\n低频工具 ({len(report['low_frequency'])}):")
        if report["low_frequency"]:
            for item in report["low_frequency"]:
                lines.append(
                    f"  - {item['tool']}: {item['calls']} 次 | "
                    f"错误率 {item['error_rate'] * 100:.1f}% | 平均 {item['avg_duration_ms']:.2f} ms"
                )
        else:
            lines.append("  (无)")
    lines.append(f"\n未调用工具 ({len(report['unused'])}):")
    if report["unused"]:
        lines.append("  " + ", ".join(report["unused"]))
    else:
        lines.append("  (无)")
    return "\n".join(lines)
