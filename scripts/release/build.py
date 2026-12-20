"""Build from the public tag only. Run in the read-only Actions job."""
import argparse
import asyncio
import json
import re
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

from common import NAME, URL, asset_url, lobe_manifest, require, save_json, sha, stem, version

TEMPLATES = Path(__file__).resolve().parents[2]
BASE = set(("server.py control_center.py henubci.py service.py console.py connect.py "
            "pyproject.toml uv.lock macos/vision.swift 控制中心.command 登录.command henubci.command").split())
EXTRA = set(("README.md .gitignore desktop.py make_desktop.py Codex查询.command setup-ocr.command "
             "图形控制中心.command 本人查询.command 离线图形演示.command 离线控制中心.command 离线演示.command").split())


def source_files(root):
    paths = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).decode().split("\0")
    app, extras = {}, {}
    for key in filter(None, paths):
        path = root / key
        if key in BASE or re.fullmatch(
                r"(?:henubci_mcp(?:/(?:attachments|runtime|schedule|tasks|ui))?|examples)/[a-zA-Z0-9_]+\.py", key):
            dest = app
        elif key in EXTRA or re.fullmatch(r"tests/\w+\.py|docs/[\w-]+\.md", key):
            dest = extras
        else:
            require(not key.startswith(("henubci_mcp/", "examples/")), "Review new runtime file: " + key)
            continue
        require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root),
                "Unsafe input: " + key)
        dest[key] = path.read_bytes()
    require(BASE <= app.keys(), "Incomplete tag contents")
    return app, extras


def archive(dest, files):
    require(len(files) <= 200 and sum(map(len, files.values())) <= 16 * 1024**2, "Updater limits")
    with zipfile.ZipFile(dest, "x") as z:
        for key, data in sorted(files.items()):
            item = zipfile.ZipInfo(key, (2026, 1, 1, 0, 0, 0))
            item.create_system = 3
            item.external_attr = (0o100755 if key.endswith(".command") else 0o100644) << 16
            z.writestr(item, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    require(dest.stat().st_size <= 5 * 1024**2, "Archive too large")
    digest = sha(dest.read_bytes())
    Path(str(dest) + ".sha256").write_text(f"{digest}  {dest.name}\n")
    return digest


async def inspect_tools(root, ver, flag=None):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    params = StdioServerParameters(command=sys.executable,
                                   args=[str(root / "server.py")] + ([flag] if flag else []))
    async with asyncio.timeout(90), stdio_client(params) as (r, w), ClientSession(r, w) as client:
        await client.initialize()
        tools = []
        cursor = None
        while True:
            page = await client.list_tools(cursor=cursor)
            tools.extend(t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in page.tools)
            cursor = page.nextCursor
            if not cursor:
                break
        result = await client.call_tool("diagnose_connection", {})
        require(not result.isError and result.structuredContent["result"]["serverVersion"] == ver,
                "service.VERSION and release disagree")
        if flag == "--demo":
            require(not (await client.call_tool("get_daily_briefing", {})).isError, "Demo failed")
        return tools


def build(root, out, ver):
    version(ver)
    project = tomllib.loads((root / "pyproject.toml").read_text())["project"]
    require(project["name"] == "henubci-mcp" and project["version"] == ver, "Tag/project mismatch")
    app, extras = source_files(root)
    out.mkdir(parents=True, exist_ok=True)
    prefix = stem(ver)
    archive(out / (prefix + ".zip"), {f"{prefix}/{k}": v for k, v in (app | extras).items()})
    manifest = json.loads((TEMPLATES / "packaging/mcpb/manifest.json").read_text())
    homepage = f"{URL}/releases/tag/v{ver}"
    manifest.update(version=ver, homepage=homepage)
    app["manifest.json"] = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode()
    app["README.md"] = (f"# HenuBCI MCP {ver}\n\nmacOS / Linux · uv · stdio\n\n"
        "安装目录仅限本人访问（700）。请在该目录执行 `uv run --locked --python 3.12 control_center.py`，"
        "本人在终端登录并保持窗口开启。不要在 AI 客户端输入密码。模拟体验可增加 `--demo`。"
        "任务预览需在两端启用 `--tasks`，只有 done 回执表示成功。\n\n"
        f"[完整说明]({URL}/tree/v{ver})\n").encode()
    bundle = out / (prefix + ".mcpb")
    digest = archive(bundle, app)
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(bundle) as z:
            z.extractall(tmp)
        def probe(flag=None):
            return asyncio.run(inspect_tools(Path(tmp), ver, flag))
        tools = probe()
        demo, tasks = probe("--demo"), probe("--tasks")
        names = {t["name"] for t in tools}
        require(names == {t["name"] for t in demo} and names < {t["name"] for t in tasks},
                "Unexpected tool modes")
    save_json(out / "lhm.plugin.json", lobe_manifest(ver, tools))
    record = json.loads((TEMPLATES / "server.json").read_text())
    require(record["name"] == NAME and record["repository"]["url"] == URL, "Wrong Registry namespace")
    record.update(version=ver, websiteUrl=homepage)
    record["packages"] = [{"registryType": "mcpb", "identifier": asset_url(ver, bundle.name),
                           "fileSha256": digest, "transport": {"type": "stdio"}}]
    save_json(out / "server.json", record)
    print(f"v{ver} · {len(tools)} default · {len(tasks)} task mode · {digest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("version")
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.source.resolve(), args.output.resolve(), args.version)
