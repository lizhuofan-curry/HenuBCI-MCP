"""Opt-in local launcher. Only explicitly registered, trusted sibling installations."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import tomllib

ROOT = str(Path(__file__).resolve().parents[1])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from henubci_mcp.runtime.updates import Problem, allowed, verify_sources, version


def check(path, directory=False, private=False):
    s = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if (not kind(s.st_mode) or s.st_uid != os.getuid() or
            s.st_mode & (0o077 if private else 0o022)):
        raise Problem(f"请检查文件类型、所有者和访问权限 {path.name}")


def inspect(root, idle=True):
    check(root, True, True)
    if idle and any(os.path.lexists(root/name) for name in (".personal.sock", ".approval.sock")):
        raise Problem("请先自行退出相关版本的登录和配对，再切换。")
    check(root/".venv", True)
    check(root/".venv/bin", True)
    python = root/".venv/bin/python"
    if not python.is_file() or not os.access(python, os.X_OK):
        raise Problem("请先在独立版本目录完成安装。")
    files = {}
    for name in ["*.py", "tools/*.py", "launchers/*.command", "launchers/demo/*.command",
                 "uv.lock", "pyproject.toml", "macos/*.swift",
                 "henubci_mcp/**/*.py", "examples/*.py"]:
        for p in root.glob(name):
            rel = p.relative_to(root).as_posix()
            check(p)
            if not allowed(rel) or p.resolve() != p:
                raise Problem(f"发现意外模块或链接 {rel}")
            files[rel] = p.read_bytes()
    tag = "v" + tomllib.loads(files["pyproject.toml"].decode())["project"]["version"]
    if version(tag)[:3] < (0, 10, 0):
        raise Problem("只支持 0.10.0 起的分目录安装。")
    verify_sources(files, tag)
    sums = {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}
    fingerprint = hashlib.sha256(json.dumps(sums, sort_keys=True).encode()).hexdigest()
    return dict(directory=root.name, version=tag, fingerprint=fingerprint, python=str(python.resolve()))


def saved(base, entry, idle):
    name = entry["directory"]
    if name in ("", ".", "..") or name != Path(name).name:
        raise Problem("版本目录记录无效。")
    if inspect(base/name, idle) != entry:
        raise Problem("版本文件或解释器位置已变化，停止切换或启动。")
    return base/name


def select(base, mode, name=None):
    check(base, True, True)
    file = base/".henubci-versions.json"
    # Lock the directory across atomic replacements of the manifest.
    fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        if mode == "init":
            if os.path.lexists(file):
                raise Problem("版本记录已存在，保留原记录。")
            previous = None
        else:
            check(file, private=True)
            state = json.loads(file.read_text())
            previous = state["current"]
            if mode in ("status", "run", "serve"):
                current = saved(base, previous, False)
                return state if mode == "status" else current
            if mode == "switch":
                saved(base, previous, True)
            elif mode == "rollback":
                if not state["previous"]:
                    raise Problem("尚无可回滚版本。")
                # An incomplete current installation must not prevent recovery.
                old = previous["directory"]
                if old in ("", ".", "..") or old != Path(old).name:
                    raise Problem("当前记录无效。")
                if any(os.path.lexists(base/old/n) for n in (".personal.sock", ".approval.sock")):
                    raise Problem("请先退出当前版本连接。")
                saved(base, state["previous"], True)
                current = state["previous"]
            else:
                raise Problem("未知操作。")
        if mode in ("init", "switch"):
            if not name or name in (".", "..") or Path(name).name != name:
                raise Problem("请指定本目录下单个版本文件夹名。")
            current = inspect(base/name)
            if previous == current:
                return state
        state = dict(current=current, previous=previous)
        temp = None
        try:
            with tempfile.NamedTemporaryFile("w", dir=base, delete=False) as f:
                temp = Path(f.name)
                json.dump(state, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp, file)
        finally:
            if temp:
                temp.unlink(missing_ok=True)
        return state
    finally:
        os.close(fd)


def main():
    p = argparse.ArgumentParser(description="只管理指定私有目录内已安装的可信版本，不更改客户端配置。")
    p.add_argument("base", type=Path)
    p.add_argument("mode", choices=["init", "switch", "rollback", "status", "serve", "run"])
    p.add_argument("args", nargs=argparse.REMAINDER)
    a = p.parse_args()
    register = a.mode in ("init", "switch")
    if a.mode not in ("serve", "run") and len(a.args) != int(register):
        p.error("init 和 switch 需要一个版本文件夹名，status 和 rollback 无需参数。")
    try:
        target = select(a.base.resolve(strict=True), a.mode, a.args[0] if register else None)
        if isinstance(target, dict):
            print(json.dumps(target, indent=2, ensure_ascii=False))
            return
        os.environ["HENUBCI_CALL_DIR"] = os.getcwd()
        os.chdir(target)
        python = str(target/".venv/bin/python")
        script = "server.py" if a.mode == "serve" else "henubci.py"
        os.execv(python, [python, "-EsB", script, *a.args])
    except (OSError, KeyError, TypeError, ValueError, Problem) as exc:
        sys.exit(f"版本操作已停止，请核对目录、版本记录和安装完整性。{exc}")


if __name__ == "__main__":
    main()
