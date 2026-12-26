"""Explicit side-by-side updates from the project's stable GitHub releases."""

import hashlib
import os
import subprocess
from io import BytesIO
from pathlib import Path
import re
import stat
import shutil
import unicodedata
import tempfile
import tomllib
import zipfile
from henubci_mcp.attachments.local_files import Problem

REPO = "lizhuofan-curry/HenuBCI-MCP"


def version(value):
    if not isinstance(value, str):
        raise Problem("版本格式无法验证。")
    match = re.fullmatch(r"v?([0-9]{1,5})\.([0-9]{1,5})\.([0-9]{1,5})(?:(?:\.dev([0-9]{1,5}))|(?:-rc\.([1-9][0-9]{0,4})))?", value)
    if not match:
        raise Problem("版本格式无法验证。")
    # Only a plain x.y.z may be selected by the stable updater.
    return (*map(int, match.groups()[:3]), match[4] is None and match[5] is None,
            match[5] is not None, int(match[4] or match[5] or 0))


def latest(client):
    info = client.get(f"https://api.github.com/repos/{REPO}/releases/latest").raise_for_status().json()
    tag = info["tag_name"]
    if (info["draft"] is not False or info["prerelease"] is not False
            or not version(tag)[3] or not tag.startswith("v")):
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
    if not version(tag)[3] or not tag.startswith("v"):
        raise Problem("无效版本。")
    stem = "HenuBCI-MCP-" + tag
    url = f"https://github.com/{REPO}/releases/download/{tag}/{stem}.zip"
    try:
        check = fetch(client, url + ".sha256", 512).decode("ascii").split()
    except UnicodeDecodeError as exc:
        raise Problem("校验文件无效，未安装。") from exc
    if len(check) != 2 or not re.fullmatch("[0-9a-f]{64}", check[0]) or check[1] != stem + ".zip":
        raise Problem("校验文件与版本不匹配，未安装。")
    archive = fetch(client, url, 5 * 1024 * 1024)
    if check != [hashlib.sha256(archive).hexdigest(), stem + ".zip"]:
        raise Problem("校验失败，未安装。")
    try:
        return extract(archive, tag, parent)
    except (zipfile.BadZipFile, UnicodeError, tomllib.TOMLDecodeError, KeyError, TypeError, NotImplementedError) as exc:
        raise Problem("升级包损坏或版本信息无效，原目录未替换。") from exc


MODERN_FILES = {
    "henubci.py", "launchers/henubci.command", "launchers/安装.command", "tools/console.py",
    "henubci_mcp/runtime/catalog.py", "henubci_mcp/runtime/clients.py",
    "henubci_mcp/runtime/discovery.py", "henubci_mcp/runtime/cli_options.py",
    "henubci_mcp/schedule/planning.py", "henubci_mcp/tasks/interactive.py",
}


V11_FILES = {
    "tools/desktop_wheel.py", "tools/versions.py",
    "launchers/版本管理.command", "henubci_mcp/tasks/coordination.py",
}


def verify_sources(sources, tag):
    required = {"server.py", "connect.py", "uv.lock", "pyproject.toml", "service.py"}
    if not required <= sources.keys():
        raise Problem("升级包缺少必要文件。")
    project = tomllib.loads(sources["pyproject.toml"].decode())["project"]
    if project["version"] != tag[1:]:
        raise Problem("版本与发行标签不一致。")
    if version(tag)[:3] < (0, 10, 0):
        return
    required = MODERN_FILES | (V11_FILES if version(tag)[:3] >= (0, 11, 0) else set())
    if not required <= sources.keys():
        raise Problem("升级包缺少客户端或分组模块，已保留原安装。")
    packages = tomllib.loads(sources["uv.lock"].decode())["package"]
    locked = [item["version"] for item in packages if item["name"] == "henubci-mcp"]
    declared = re.findall(r'^VERSION = "([^"]+)"$', sources["service.py"].decode(), re.M)
    if (project["name"] != "henubci-mcp" or declared != [tag[1:]]
            or locked != [tag[1:].replace("-rc.", "rc")]):
        raise Problem("客户端、服务与依赖锁文件版本不一致，未安装。")


def install_dependencies(uv, target):
    # An inherited UV_PROJECT_ENVIRONMENT can otherwise replace the running venv.
    env = os.environ.copy()
    for key in ("VIRTUAL_ENV", "UV_PROJECT", "UV_WORKING_DIRECTORY"):
        env.pop(key, None)
    env["UV_PROJECT_ENVIRONMENT"] = str(target.resolve() / ".venv")
    try:
        subprocess.run([uv, "sync", "--locked", "--no-build", "--no-install-project"], cwd=target,
                       env=env, check=True, timeout=180)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Problem(f"依赖安装失败，原目录未切换。请在新目录 {target} 检查 uv 和依赖。") from exc


def extract(archive, tag, parent):
    stem = "HenuBCI-MCP-" + tag
    with zipfile.ZipFile(BytesIO(archive)) as z:
        if len(z.infolist()) > 200 or sum(e.file_size for e in z.infolist()) > 16 * 1024 * 1024:
            raise Problem("升级包大小异常。")
        sources = {}
        seen = set()
        for entry in z.infolist():
            name = entry.filename.removeprefix(stem + "/")
            if (
                name == entry.filename
                or ".." in name.split("/")
                or "\\" in name
                or name.startswith("/")
                or stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFREG, stat.S_IFDIR)
                or entry.flag_bits & 1
                or entry.orig_filename != entry.filename
            ):
                raise Problem("升级包路径异常。")
            if entry.is_dir() or name.startswith(".github/"):
                continue
            normalized = unicodedata.normalize("NFC", name).casefold()
            if normalized in seen or not allowed(name):
                raise Problem("升级包包含重复或未预期文件。请核对版本并按说明并排安装。")
            seen.add(normalized)
            sources[name] = z.read(entry)
        verify_sources(sources, tag)
        folder = Path(tempfile.mkdtemp(prefix=stem + "-", dir=parent))
        try:
            for name, content in sources.items():
                path = folder / name
                path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with path.open("xb") as out:
                    out.write(content)
                path.chmod(0o700 if name.endswith(".command") else 0o600)
        except BaseException:
            shutil.rmtree(folder)
            raise
    return folder


# Legacy consumers still need the original, smaller runtime layout. This rule
# is also imported by the offline packager before it emits any release asset.
def allowed(name, *, legacy=False):
    if re.fullmatch(
        r"[\w-]+\.(py|swift|command)|README\.md|pyproject\.toml|uv\.lock|\.gitignore"
        r"|launchers/(?:README\.md|(?:demo/)?[\w-]+\.command)"
        r"|(?:henubci_mcp(?:/(?:tasks|schedule|runtime|attachments|ui|queries))?|tools|tests|examples)/[a-zA-Z0-9_]+\.py"
        r"|macos/vision\.swift|docs/(?:[a-z0-9-]+/)?[a-zA-Z0-9_-]+\.md", name
    ):
        return True
    return not legacy and name in {
        "LICENSE", "NOTICE", "CONTRIBUTING.md", "skills/henubci/SKILL.md",
        "skills/henubci/agents/openai.yaml", "examples/config.json",
    }
