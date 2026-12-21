"""Pure configuration renderers. No filesystem writes and no identity data."""
import json

CLIENTS = ("codex", "antigravity", "dsh", "vscode", "claude", "cursor", "generic")
NAME = "henubci_preview"


def render(root, *, client=None, format=None, machine=False, demo=False,
           tasks=False, dynamic=False, profile=None):
    """The caller checks task mode and profile selection before rendering."""
    command = str(root / ".venv/bin/python")
    args = [str(root / "server.py")]
    if demo:
        args.append("--demo")
    if tasks:
        args.append("--tasks")
    if dynamic:
        args.append("--dynamic")
    if profile:
        args.extend(["--profile", profile])
    if client and client not in CLIENTS:
        raise ValueError("未知客户端。")
    if client and format:
        raise ValueError("--client 已确定配置格式，请勿同时指定 --format。")
    if client == "codex" or format == "toml":
        if machine:
            raise ValueError("TOML 与 --json 不能同时使用。")
        return "\n".join([f"[mcp_servers.{NAME}]",
                          "command = " + json.dumps(command, ensure_ascii=False),
                          "args = " + json.dumps(args, ensure_ascii=False)]
                         + (["tool_timeout_sec = 180"] if tasks else []))
    launch = dict(command=command, args=args)
    if client == "vscode":
        result = {"servers": {NAME: dict(type="stdio", **launch)}}
    elif client == "dsh":
        # JSON is a YAML subset. Insert one scoped plugin without replacing a
        # manager's existing servers map or interpolating credential templates.
        result = [{"insert": [{
            "id": "mcp-henubci-preview",
            "name": "@deepseek-ai/dsh-mcp-client",
            "config": dict(serverName=NAME, transport="stdio", toolCallTimeoutMs=180000, **launch),
        }]}]
    else:
        result = {"mcpServers": {NAME: launch}}
    return json.dumps(result, ensure_ascii=False, indent=2)
