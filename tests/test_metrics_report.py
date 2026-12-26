"""Unit tests for local tool usage analytics and offline CLI metrics subcommand."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import henubci
from henubci_mcp.runtime import tool_metrics as m


def _seed_db(path: Path, rows):
    conn = sqlite3.connect(path)
    try:
        with conn:
            conn.execute(
                """CREATE TABLE counts(
                    day TEXT, tool TEXT, ok INTEGER, ms INTEGER, n INTEGER,
                    PRIMARY KEY(day,tool,ok,ms)) WITHOUT ROWID"""
            )
            conn.executemany("INSERT INTO counts VALUES (?,?,?,?,?)", rows)
    finally:
        conn.close()


class UsageReportTests(unittest.TestCase):
    def test_missing_and_empty_db(self):
        catalog = {"tool_a", "tool_b", "tool_c"}
        with tempfile.TemporaryDirectory() as root:
            missing = Path(root) / "does-not-exist.sqlite3"
            report = m.usage_report(catalog_tools=catalog, db_path=missing, top_n=2)
            self.assertFalse(missing.exists())
            self.assertFalse(report["db_exists"])
            self.assertEqual(report["high_frequency"], [])
            self.assertEqual(report["low_frequency"], [])
            self.assertEqual(report["unused"], ["tool_a", "tool_b", "tool_c"])
            self.assertEqual(
                report["summary"],
                {
                    "known_tools": 3,
                    "called_tools": 0,
                    "unused_tools": 3,
                    "total_calls": 0,
                    "total_errors": 0,
                    "error_rate": 0.0,
                    "avg_duration_ms": 0.0,
                },
            )

            # Zero-byte file should also be handled cleanly.
            zero_file = Path(root) / "empty.sqlite3"
            zero_file.write_bytes(b"")
            zero_report = m.usage_report(catalog_tools=catalog, db_path=zero_file, top_n=2)
            self.assertTrue(zero_report["db_exists"])
            self.assertEqual(zero_report["summary"]["total_calls"], 0)
            self.assertEqual(zero_report["unused"], ["tool_a", "tool_b", "tool_c"])

            # Valid SQLite file without counts table.
            no_table = Path(root) / "notable.sqlite3"
            sqlite3.connect(no_table).close()
            no_table_report = m.usage_report(catalog_tools=catalog, db_path=no_table, top_n=2)
            self.assertEqual(no_table_report["summary"]["total_calls"], 0)
            self.assertEqual(no_table_report["unused"], ["tool_a", "tool_b", "tool_c"])

    def test_three_bucket_classification_and_math(self):
        catalog = {"list_tasks", "get_task_detail", "search_members", "watch_task", "unused_tool"}
        with tempfile.TemporaryDirectory() as root:
            db = Path(root) / "usage.sqlite3"
            # list_tasks: 6 ok @ 10ms + 2 err @ 30ms -> 8 calls, 2 err (0.25), avg = (60+60)/8 = 15.0 ms
            # get_task_detail: 4 ok @ 25ms + 1 err @ 50ms -> 5 calls, 1 err (0.2), avg = (100+50)/5 = 30.0 ms
            # search_members: 2 ok @ 5ms + 1 ok @ 20ms -> 3 calls, 0 err (0.0), avg = (10+20)/3 = 10.0 ms
            # watch_task: 1 err @ 40ms -> 1 call, 1 err (1.0), avg = 40.0 ms
            _seed_db(
                db,
                [
                    ("2026-12-20", "list_tasks", 1, 10, 4),
                    ("2026-12-21", "list_tasks", 1, 10, 2),
                    ("2026-12-21", "list_tasks", 0, 30, 2),
                    ("2026-12-21", "get_task_detail", 1, 25, 4),
                    ("2026-12-21", "get_task_detail", 0, 50, 1),
                    ("2026-12-22", "search_members", 1, 5, 2),
                    ("2026-12-22", "search_members", 1, 20, 1),
                    ("2026-12-22", "watch_task", 0, 40, 1),
                ],
            )
            report = m.usage_report(catalog_tools=catalog, db_path=db, top_n=2)
            self.assertEqual(
                [x["tool"] for x in report["high_frequency"]],
                ["list_tasks", "get_task_detail"],
            )
            self.assertEqual(
                [x["tool"] for x in report["low_frequency"]],
                ["search_members", "watch_task"],
            )
            self.assertEqual(report["unused"], ["unused_tool"])

            self.assertEqual(
                report["high_frequency"][0],
                {
                    "tool": "list_tasks",
                    "calls": 8,
                    "errors": 2,
                    "error_rate": 0.25,
                    "avg_duration_ms": 15.0,
                },
            )
            self.assertEqual(
                report["high_frequency"][1],
                {
                    "tool": "get_task_detail",
                    "calls": 5,
                    "errors": 1,
                    "error_rate": 0.2,
                    "avg_duration_ms": 30.0,
                },
            )
            self.assertEqual(
                report["low_frequency"][0],
                {
                    "tool": "search_members",
                    "calls": 3,
                    "errors": 0,
                    "error_rate": 0.0,
                    "avg_duration_ms": 10.0,
                },
            )
            self.assertEqual(
                report["low_frequency"][1],
                {
                    "tool": "watch_task",
                    "calls": 1,
                    "errors": 1,
                    "error_rate": 1.0,
                    "avg_duration_ms": 40.0,
                },
            )

            # Totals: 17 calls, 4 errors -> 4/17 = 0.2353, total ms = 120 + 150 + 30 + 40 = 340 -> 20.0 ms
            self.assertEqual(
                report["summary"],
                {
                    "known_tools": 5,
                    "called_tools": 4,
                    "unused_tools": 1,
                    "total_calls": 17,
                    "total_errors": 4,
                    "error_rate": round(4 / 17, 4),
                    "avg_duration_ms": 20.0,
                },
            )


class MetricsCliTests(unittest.TestCase):
    def test_cli_metrics_json_and_human_offline(self):
        with tempfile.TemporaryDirectory() as root:
            db = Path(root) / "cli-usage.sqlite3"
            _seed_db(
                db,
                [
                    ("2026-12-25", "list_tasks", 1, 12, 3),
                    ("2026-12-25", "list_tasks", 0, 24, 1),
                    ("2026-12-25", "search_members", 1, 8, 1),
                ],
            )
            with patch("henubci.call_local", side_effect=AssertionError("must run offline")):
                out_json = io.StringIO()
                with redirect_stdout(out_json):
                    code = henubci.main(["metrics", "--db", str(db), "--top", "1", "--json"])
                self.assertEqual(code, 0)
                payload = json.loads(out_json.getvalue())
                self.assertEqual([x["tool"] for x in payload["high_frequency"]], ["list_tasks"])
                self.assertEqual([x["tool"] for x in payload["low_frequency"]], ["search_members"])
                self.assertGreater(payload["summary"]["known_tools"], 2)
                self.assertEqual(payload["high_frequency"][0]["error_rate"], 0.25)
                self.assertEqual(payload["high_frequency"][0]["avg_duration_ms"], 15.0)
                self.assertNotIn("list_tasks", payload["unused"])
                self.assertNotIn("search_members", payload["unused"])

                out_text = io.StringIO()
                with redirect_stdout(out_text):
                    code = henubci.main(["metrics", "--db", str(db), "--top", "1"])
                self.assertEqual(code, 0)
                text = out_text.getvalue()
                self.assertIn("本机工具调用统计", text)
                self.assertIn("list_tasks", text)
                self.assertIn("search_members", text)
                self.assertIn("未调用工具", text)

    def test_cli_metrics_empty_default_db_offline(self):
        with (
            tempfile.TemporaryDirectory() as root,
            patch.object(m, "DB", Path(root) / "missing.sqlite3"),
            patch("henubci.call_local", side_effect=AssertionError("must run offline")),
        ):
            out = io.StringIO()
            with redirect_stdout(out):
                code = henubci.main(["metrics", "--json"])
            self.assertEqual(code, 0)
            payload = json.loads(out.getvalue())
            self.assertFalse(payload["db_exists"])
            self.assertEqual(payload["summary"]["total_calls"], 0)
            self.assertEqual(payload["high_frequency"], [])
            self.assertEqual(payload["low_frequency"], [])


if __name__ == "__main__":
    unittest.main()
