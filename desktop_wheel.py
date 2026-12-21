"""Optional offline Qt install from a wheel named and hashed in uv.lock."""
import hashlib
from importlib import metadata
from pathlib import Path
import subprocess
import sys
import tomllib
from urllib.parse import urlsplit


def requirement(lock, wheel):
    qt, = (p for p in lock["package"] if p["name"] == "pyside6-essentials")
    matches = [w["hash"] for w in qt["wheels"] if Path(urlsplit(w["url"]).path).name == wheel.name]
    if len(matches) != 1 or not wheel.is_file():
        raise ValueError("当前 uv.lock 不包含该 PySide6 文件。")
    with wheel.open("rb") as src:
        digest = hashlib.file_digest(src, "sha256").hexdigest()
    if matches[0] != "sha256:" + digest:
        raise ValueError("PySide6 文件校验失败。")
    return f"pyside6-essentials @ {wheel.as_uri()} --hash={matches[0]}\n"


def main(mode, filename):
    if Path(sys.prefix).resolve() != Path(".venv").resolve():
        raise ValueError("必须使用本目录的独立 Python 环境。")
    lock = tomllib.loads(Path("uv.lock").read_text())
    req = requirement(lock, Path(filename).resolve(strict=True))
    if mode == "install":
        subprocess.run(["uv", "pip", "install", "--offline", "--python", sys.executable,
                        "--no-deps", "--require-hashes", "--only-binary", ":all:", "-r", "-"],
                       input=req, text=True, check=True)
    for p in lock["package"]:
        if p["name"] in ("pyside6-essentials", "shiboken6") and metadata.version(p["name"]) != p["version"]:
            raise ValueError("桌面组件版本不匹配。")
    subprocess.run(["uv", "pip", "check", "--offline", "--python", sys.executable], check=True)


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (ValueError, OSError, metadata.PackageNotFoundError, subprocess.CalledProcessError) as error:
        sys.exit(f"离线桌面组件检查失败，请核对本机安装包和 uv 缓存。{error}")
