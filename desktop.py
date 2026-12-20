"""Backwards-compatible launcher for the optional desktop control center."""
from henubci_mcp.ui.desktop import main

if __name__ == "__main__":
    raise SystemExit(main())
