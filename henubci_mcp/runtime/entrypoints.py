"""Console script entry points for running HenuBCI CLI and control center."""

import os
from pathlib import Path
import sys


def _source_root(marker: str) -> Path | None:
    """Locate the local source tree containing the requested entry script."""
    candidates = [
        Path.cwd(),
        Path(__file__).resolve().parents[2],
    ]
    for base in candidates:
        if (base / marker).is_file() and (base / "pyproject.toml").is_file():
            return base
    return None


def _run_local(marker: str, module_name: str, pass_argv: bool = False) -> int:
    root = _source_root(marker)
    if root is None:
        print(
            f"未找到本机源码目录中的 {marker}。请在 HenuBCI-MCP 源码目录中运行，"
            "或使用 `henubci-mcp --demo` 启动离线模拟服务。",
            file=sys.stderr,
        )
        return 2
    os.environ.setdefault("HENUBCI_CALL_DIR", os.getcwd())
    os.chdir(root)
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    import importlib
    mod = importlib.import_module(module_name)
    try:
        result = mod.main(sys.argv[1:]) if pass_argv else mod.main()
        return int(result) if isinstance(result, int) else 0
    except (EOFError, KeyboardInterrupt):
        return 130


def cli() -> None:
    """Entry point for the `henubci` command."""
    raise SystemExit(_run_local("henubci.py", "henubci", pass_argv=True))


def center() -> None:
    """Entry point for the `henubci-center` command."""
    raise SystemExit(_run_local("control_center.py", "control_center", pass_argv=False))
