"""Build from the public tag only. Run in the read-only Actions job."""
import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

from common import channels, client_document, NAME, URL, asset_url, demo_args, lobe_manifest, require, save_json, sha, stem, version

TEMPLATES = Path(__file__).resolve().parents[2]
BASE = set(("server.py control_center.py henubci.py service.py tools/console.py connect.py "
            "pyproject.toml uv.lock macos/vision.swift launchers/控制中心.command launchers/登录.command launchers/henubci.command").split())
EXTRA = set(("README.md .gitignore launchers/README.md tools/__init__.py tools/desktop.py tools/make_desktop.py "
             "launchers/Codex查询.command launchers/setup-ocr.command "
             "launchers/图形控制中心.command launchers/本人查询.command "
             "launchers/demo/离线图形演示.command launchers/demo/离线控制中心.command launchers/demo/离线演示.command").split())


def source_files(root):
    paths = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).decode().split("\0")
    app, extras = {}, {}
    for key in filter(None, paths):
        path = root / key
        if key in BASE or re.fullmatch(
                r"(?:henubci_mcp(?:/(?:attachments|queries|runtime|schedule|tasks|ui))?|examples)/[a-zA-Z0-9_]+\.py", key):
            dest = app
        elif key in EXTRA or re.fullmatch(r"tests/\w+\.py|docs/(?:[a-z0-9-]+/)?[\w-]+\.md", key):
            dest = extras
        else:
            require(not key.startswith(("henubci_mcp/", "examples/")), "Review new runtime file: " + key)
            continue
        require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root),
                "Unsafe input: " + key)
        dest[key] = client_document(key, path.read_bytes())
    require(BASE <= app.keys(), "Incomplete tag contents")
    # Older stable tags have no launcher, pairing shortcut or license files.
    for name in ("launchers/版本管理.command", "launchers/安装.command", "launchers/对话配对.command",
                 "tools/versions.py", "tools/desktop_wheel.py",
                 "examples/antigravity_acp.py", "examples/inline_demo.py", "LICENSE", "NOTICE"):
        if name not in paths:
            continue
        path = root / name
        require(path.is_file() and not path.is_symlink(), "Unsafe input: " + name)
        target = "docs/" + name + ".md" if name in ("LICENSE", "NOTICE") else name
        app[target] = path.read_bytes()
        if target != name and "README.md" in extras:
            extras["README.md"] = extras["README.md"].replace(
                f"({name})".encode(), f"({target})".encode())
    # Hatch requires the project readme when the bundled project is built.
    if "readme" in tomllib.loads(app["pyproject.toml"].decode())["project"]:
        app["README.md"] = extras.pop("README.md")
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


async def collect(method, field):
    items, cursor, seen = [], None, set()
    while True:
        page = await method(cursor=cursor)
        items.extend(x.model_dump(mode="json", by_alias=True, exclude_none=True)
                     for x in getattr(page, field))
        cursor = page.nextCursor
        if not cursor:
            return items
        require(cursor not in seen, "Repeated discovery cursor")
        seen.add(cursor)


async def inspect_tools(root, ver, flag=None, args=None):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    if args:
        uv_env = {k: os.environ[k] for k in ("UV_CACHE_DIR","UV_OFFLINE","UV_TOOL_DIR","UV_TOOL_BIN_DIR")
                  if k in os.environ}
        params = StdioServerParameters(command="uvx", args=args, cwd=str(root), env=uv_env)
    else:
        params = StdioServerParameters(command=sys.executable,
                                       args=[str(root / "server.py")] + ([flag] if flag else []))
    async with asyncio.timeout(180), stdio_client(params) as (r, w), ClientSession(r, w) as client:
        await client.initialize()
        tools = await collect(client.list_tools, "tools")
        prompts = await collect(client.list_prompts, "prompts")
        resources = await collect(client.list_resources, "resources")
        for prompt in prompts:
            require((await client.get_prompt(prompt["name"])).messages, "Empty prompt")
        for resource in resources:
            require((await client.read_resource(resource["uri"])).contents, "Empty guide")
        resources = [{k: res[k] for k in ("name", "uri", "mimeType")} for res in resources]
        result = await client.call_tool("diagnose_connection", {})
        require(not result.isError and result.structuredContent["result"]["serverVersion"] == ver,
                "service.VERSION and release disagree")
        if flag == "--demo":
            demo = await client.call_tool("get_daily_briefing", {})
            require(not demo.isError and demo.structuredContent["source"] == "模拟数据", "Demo failed")
        return tools, prompts, resources


def build(root, out, ver):
    version(ver)
    project = tomllib.loads((root / "pyproject.toml").read_text())["project"]
    require(project["name"] == "henubci-mcp" and project["version"] == ver, "Tag/project mismatch")
    app, extras = source_files(root)
    out.mkdir(parents=True, exist_ok=True)
    prefix = stem(ver)
    zip_digest = archive(out / (prefix + ".zip"), {f"{prefix}/{k}": v for k, v in (app | extras).items()})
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
        tools, prompts, resources = probe()
        demo, tasks = probe("--demo"), probe("--tasks")
        names = {t["name"] for t in tools}
        require(names == {t["name"] for t in demo[0]} and names < {t["name"] for t in tasks[0]},
                "Unexpected tool modes")
        require(demo[1:] == tasks[1:] == (prompts, resources), "Mode-specific public guides")
    if version(ver) >= (0, 8, 0):
        args = demo_args(ver, zip_digest)
        args[args.index("--from") + 1] = f"henubci-mcp@{(out / (prefix + '.zip')).as_uri()}#sha256={zip_digest}"
        with tempfile.TemporaryDirectory() as clean:
            actual = asyncio.run(inspect_tools(Path(clean), ver, "--demo", args))
            require(actual == demo, "Automatic installation differs from source demo")
    save_json(out / "lhm.plugin.json", lobe_manifest(ver, tools, prompts, resources, zip_digest))
    record = json.loads((TEMPLATES / "server.json").read_text())
    require(record["name"] == NAME and record["repository"]["url"] == URL, "Wrong Registry namespace")
    record.update(version=ver, websiteUrl=homepage)
    record["packages"] = [{"registryType": "mcpb", "identifier": asset_url(ver, bundle.name),
                           "fileSha256": digest, "transport": {"type": "stdio"}}]
    save_json(out / "server.json", channels(record, ver))
    print(f"v{ver} · {len(tools)} default · {len(tasks[0])} task mode · {len(prompts)} prompts · {len(resources)} resources · {digest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("version")
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.source.resolve(), args.output.resolve(), args.version)
