"""Explicit side-by-side updates from the project's stable GitHub releases."""

import hashlib
from io import BytesIO
from pathlib import Path
import re
import stat
import tempfile
import tomllib
import zipfile
from henubci_mcp.attachments.local_files import Problem

REPO = "lizhuofan-curry/HenuBCI-MCP"


def version(value):
    match = re.fullmatch(r"v?([0-9]{1,5})\.([0-9]{1,5})\.([0-9]{1,5})(?:(?:\.dev([0-9]{1,5}))|(?:-rc\.([1-9][0-9]{0,4})))?", value)
    if not match:
        raise Problem("版本格式无法验证。")
    # Only a plain x.y.z may be selected by the stable updater.
    return (*map(int, match.groups()[:3]), match[4] is None and match[5] is None,
            match[5] is not None, int(match[4] or match[5] or 0))


def latest(client):
    info = client.get(f"https://api.github.com/repos/{REPO}/releases/latest").raise_for_status().json()
    tag = info["tag_name"]
    if info["draft"] or info["prerelease"] or not tag.startswith("v") or not version(tag)[3]:
        raise Problem("没有可验证的稳定版。")
    return tag


def fetch(client, url, limit):
    with client.stream("GET", url, follow_redirects=True) as resp:
        resp.raise_for_status()
        if resp.url.scheme != "https" or resp.url.host not in {
            "github.com",
            "release-assets.githubusercontent.com",
            "objects.githubusercontent.com",
        }:
            raise Problem("发布包下载地址异常。")
        buf = bytearray()
        for chunk in resp.iter_bytes(65536):
            if len(buf) + len(chunk) > limit:
                raise Problem("升级文件过大。")
            buf.extend(chunk)
        return bytes(buf)


def stage(client, tag, parent):
    if not tag.startswith("v") or not version(tag)[3]:
        raise Problem("无效版本。")
    stem = "HenuBCI-MCP-" + tag
    url = f"https://github.com/{REPO}/releases/download/{tag}/{stem}.zip"
    check = fetch(client, url + ".sha256", 512).decode().split()
    archive = fetch(client, url, 5 * 1024 * 1024)
    if check != [hashlib.sha256(archive).hexdigest(), stem + ".zip"]:
        raise Problem("校验失败，未安装。")
    with zipfile.ZipFile(BytesIO(archive)) as z:
        if len(z.infolist()) > 200 or sum(e.file_size for e in z.infolist()) > 16 * 1024 * 1024:
            raise Problem("升级包大小异常。")
        sources = {}
        for entry in z.infolist():
            name = entry.filename.removeprefix(stem + "/")
            if (
                name == entry.filename
                or ".." in name.split("/")
                or "\\" in name
                or name.startswith("/")
                or stat.S_ISLNK(entry.external_attr >> 16)
            ):
                raise Problem("升级包路径异常。")
            if entry.is_dir() or name.startswith(".github/"):
                continue
            if (
                not re.fullmatch(
                    r"[\w-]+\.(py|swift|command)|README\.md|pyproject\.toml|uv\.lock|\.gitignore"
                    r"|(?:henubci_mcp(?:/(?:tasks|schedule|runtime|attachments|ui))?|tests|examples)/[a-zA-Z0-9_]+\.py"
                    r"|macos/vision\.swift|docs/[a-zA-Z0-9_-]+\.md", name
                )
                or name in sources
            ):
                raise Problem("升级包包含未预期文件。")
            sources[name] = z.read(entry)
        if not {"server.py", "connect.py", "uv.lock", "pyproject.toml", "service.py"} <= sources.keys():
            raise Problem("升级包缺少必要文件。")
        if tomllib.loads(sources["pyproject.toml"].decode())["project"]["version"] != tag[1:]:
            raise Problem("版本与发行标签不一致。")
        folder = Path(tempfile.mkdtemp(prefix=stem + "-", dir=parent))
        for name, content in sources.items():
            path = folder / name
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.write_bytes(content)
            path.chmod(0o700 if name.endswith(".command") else 0o600)
    return folder
