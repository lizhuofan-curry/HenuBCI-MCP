import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from henubci_mcp.runtime import tool_metrics as m


class Timing(unittest.TestCase):
    def test_totals(self):
        with (
            tempfile.TemporaryDirectory() as root,
            patch.object(m, "DB", Path(root) / "data.sqlite"),
            patch.dict(m.os.environ, HENUBCI_MCP_STATS="1"),
        ):
            fn = m.timed("list_tasks", lambda **kw: kw)
            bad = m.timed("list_tasks", lambda: 1 / 0)
            with patch.object(m, "perf_counter_ns", side_effect=[0, 5000000] * 3):
                for i in range(2):
                    self.assertEqual(fn(secret="private"), {"secret": "private"})
                with self.assertRaises(ZeroDivisionError):
                    bad()
            db = m.sqlite3.connect(m.DB)
            self.assertEqual(
                db.execute("SELECT tool,ok,ms,n FROM counts ORDER BY ok").fetchall(),
                [("list_tasks", 0, 5, 1), ("list_tasks", 1, 5, 2)],
            )
            db.close()
            self.assertNotIn(b"private", m.DB.read_bytes())

    def test_failure_isolation(self):
        with patch.object(m, "record", side_effect=OSError):
            self.assertEqual(m.timed("list_tasks", lambda: 42)(), 42)
            with self.assertRaises(ZeroDivisionError):
                m.timed("list_tasks", lambda: 1 / 0)()
