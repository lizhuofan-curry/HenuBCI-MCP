"""Shared release rules. No user credentials or project imports."""
import hashlib
import json
import re
import urllib.error
import urllib.request
from pathlib import Path

REPO = "lizhuofan-curry/HenuBCI-MCP"
URL = "https://github.com/" + REPO
NAME = "io.github.lizhuofan-curry/henubci-mcp"
PLUGIN = "lizhuofan-curry-henubci-mcp"
REGISTRY = "https://registry.modelcontextprotocol.io/v0.1/servers/" + NAME.replace("/", "%2F")
SEMVER = r"(?:0|[1-9]\d{0,4})\.(?:0|[1-9]\d{0,4})\.(?:0|[1-9]\d{0,4})"


def client_document(path, data):
    """Keep source-only directories navigable from either client archive."""
    if not path.endswith(".md"):
        return data
    prefix = "../" * path.count("/")
    for target in ("mobile/", "adapters/dsh/", "skills/henubci/", "packaging/mcpb/", "scripts/release/",
                   "mobile/README.md", "mobile/CLAUDE.md"):
        view = "tree" if target.endswith("/") else "blob"
        data = data.replace(
            f"]({prefix}{target})".encode(),
            f"]({URL}/{view}/main/{target})".encode(),
        )
    return data


def require(ok, message):
    if not ok:
        raise ValueError(message)


def version(value):
    require(isinstance(value, str) and re.fullmatch(SEMVER, value, re.ASCII),
            "Expected a stable x.y.z version")
    return tuple(map(int, value.split(".")))


def stable(release):
    tag = release["tag_name"]
    require(release["draft"] is False and release["prerelease"] is False
            and tag.startswith("v"), "Only published stable tags are supported")
    version(tag[1:])
    return tag[1:]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def get(url, limit=2_000_000):
    request = urllib.request.Request(url, headers={"User-Agent": "HenuBCI-MCP-release"})
    with urllib.request.urlopen(request, timeout=30) as response:
        require(response.url.startswith("https://"), "Insecure redirect")
        data = response.read(limit + 1)
        require(len(data) <= limit, "Response too large")
        return data


def registry(ver):
    if ver != "latest":
        version(ver)
    try:
        return json.loads(get(f"{REGISTRY}/versions/{ver}"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


REMOTE = "https://schedule.henubci.cn/connect/mcp"


def channels(record, ver):
    record.pop("remotes", None)
    if version(ver) >= (0, 13, 0):
        record["remotes"] = [{"type":"streamable-http", "url":REMOTE}]
    return record


def python_package(ver):
    return {"registryType":"pypi", "identifier":"henubci-mcp", "version":ver,
            "runtimeHint":"uvx", "transport":{"type":"stdio"}}


def match_record(record, ver, digest):
    require(record is not None, "Registry record not available yet")
    server = record["server"]
    meta = record["_meta"]["io.modelcontextprotocol.registry/official"]
    require(server["name"] == NAME and server["version"] == ver and meta["status"] == "active",
            "Registry identity or status mismatch")
    packages = server["packages"]
    if version(ver) >= (0, 13, 0):
        require(server.get("remotes") == [{"type":"streamable-http", "url":REMOTE}],
                "Remote address mismatch")
        packages = [p for p in packages if p["registryType"] != "pypi"]
    package, = packages
    require(package["registryType"] == "mcpb" and package["transport"]["type"] == "stdio"
            and package["identifier"] == asset_url(ver, stem(ver) + ".mcpb")
            and package["fileSha256"] == digest, "Registry package mismatch")


def stem(ver):
    version(ver)
    return "HenuBCI-MCP-v" + ver


def asset_url(ver, filename):
    return f"{URL}/releases/download/v{ver}/{filename}"


def save_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


PROMPT_ARGS = {"daily_work_plan": [], "weekly_report": [], "task_review": [],
               "deadline_analysis": ["days"], "meeting_plan": ["minutes"]}
GUIDES = ("briefing", "tasks", "workflow", "permissions")


def demo_args(ver, digest):
    require(isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest), "Missing ZIP hash")
    source = asset_url(ver, stem(ver) + ".zip")
    return ["--isolated", "--python", "3.12", "--from",
            f"henubci-mcp@{source}#sha256={digest}", "henubci-mcp", "--demo"]


def lobe_manifest(ver, tools, prompts=(), resources=(), digest=None):
    base = "/absolute/path/" + stem(ver)
    homepage = f"{URL}/releases/tag/v{ver}"
    options = []
    for demo in (False, True):
        steps = [
            f"从 {homepage} 下载稳定版 ZIP 和 .zip.sha256，核对 SHA-256 后解压到独立目录。",
            "安装 uv，在源码目录执行 chmod 700 . 和 uv sync --locked --python 3.12。",
            f"将命令和参数中的 {base} 换成解压后的实际绝对路径。",
            "无需账号。数据全部是模拟数据。" if demo else
            "在该目录运行 .venv/bin/python control_center.py，由本人核对站点并登录，保持窗口开启。不要在客户端配置里填写密码或 Cookie。",
        ]
        options.append({
            "installationMethod": "manual",
            "isRecommended": not demo,
            "description": "离线演示（模拟数据）" if demo else "本人查询（需在本机控制中心登录）",
            "connection": {"type": "stdio", "command": base + "/.venv/bin/python",
                           "args": [base + "/server.py"] + (["--demo"] if demo else [])},
            "installationDetails": {"setupSteps": steps},
        })
    if version(ver) >= (0, 8, 0):
        require(len(prompts) == len(PROMPT_ARGS) and {p["name"] for p in prompts} == PROMPT_ARGS.keys(),
                "Missing or duplicate prompt")
        for prompt in prompts:
            expected_args = [{"name": arg, "required": False} for arg in PROMPT_ARGS[prompt["name"]]]
            require(set(prompt) == {"name", "description", "arguments"}
                    and isinstance(prompt["description"], str) and 0 < len(prompt["description"]) <= 256
                    and prompt["arguments"] == expected_args, "Unexpected prompt schema")
        expected = [{"uri": "henubci://guide/" + key, "name": key + "_guide", "mimeType": "text/markdown"}
                    for key in GUIDES]
        if version(ver) >= (0, 13, 0):
            expected.append({"uri": "henubci://guide/start-here", "name": "start_here", "mimeType": "text/markdown"})
        require(sorted(resources, key=lambda r: r["uri"]) == sorted(expected, key=lambda r: r["uri"]),
                "Unexpected public guides")
        options[0]["isRecommended"] = False
        options.insert(0, {
            "installationMethod": "python", "isRecommended": True,
            "description": "一键模拟体验（需 uvx，首次联网安装，仅模拟数据）",
            "connection": {"type": "stdio", "command": "uvx", "args": demo_args(ver, digest)},
            "installationDetails": {"setupSteps": [
                "先安装 uv 并确保客户端可以运行 uvx。启动时自动安装该版本，不需要账号。",
                "此入口仅提供模拟数据。查询本人数据请使用独立目录中的手动安装选项。",
            ]},
        })
    else:
        require(not prompts and not resources, "Unexpected legacy capabilities")
    names = [t["name"] for t in tools]
    require(1 <= len(names) <= 500 and len(set(names)) == len(names)
            and {"diagnose_connection", "get_daily_briefing"} <= set(names)
            and all(re.fullmatch(r"[a-z][a-z0-9_]*", n) and not n.startswith("prepare_")
                    for n in names), "Invalid default tool set")
    summary = ("自动安装仅供模拟体验。另有本人查询和任务预览。" if prompts else
               "另有模拟模式及显式开启的任务预览。")
    return {
        "identifier": PLUGIN, "name": "HenuBCI MCP", "version": ver,
        "author": "lizhuofan-curry", "authorUrl": "https://github.com/lizhuofan-curry",
        "homepage": homepage, "tags": ["henubci", "schedules", "tasks", "reports"],
        "description": "本机查询课表、任务、待验收成果、消息、附件和七日截止日期。支持 macOS / Linux，需 uv。"
                       f"默认 {len(tools)} 项基础工具，本人查询需在同目录控制中心登录。{summary}",
        "deploymentOptions": options, "tools": tools, "resources": list(resources), "prompts": list(prompts),
    }
