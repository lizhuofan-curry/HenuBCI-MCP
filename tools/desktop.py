"""Backwards-compatible launcher for the optional desktop control center."""
from pathlib import Path
import sys

ROOT = str(Path(__file__).resolve().parents[1])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from henubci_mcp.ui.desktop import main

if __name__ == "__main__":
    raise SystemExit(main())
