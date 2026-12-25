"""Run outside the source tree after installing the wheel, including on Windows."""
import asyncio
from importlib.metadata import distribution
from pathlib import Path
import shutil
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def check(command, args, cwd):
    params = StdioServerParameters(command=command, args=args, cwd=cwd)
    async with asyncio.timeout(25), stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tools = (await client.list_tools()).tools
        assert len(tools) == 45 and not any(t.name.startswith("prepare_") for t in tools)
        assert len((await client.list_prompts()).prompts) == 5
        resources = {str(r.uri) for r in (await client.list_resources()).resources}
        guides = {"start-here", "briefing", "tasks", "workflow", "permissions"}
        assert resources == {"henubci://guide/" + key for key in guides}
        reply = await client.call_tool("get_daily_briefing", {})
        assert not reply.isError and reply.structuredContent["source"] == "模拟数据"


async def main():
    package = distribution("henubci-mcp")
    assert "mcp-name: io.github.lizhuofan-curry/henubci-mcp" in package.read_text("METADATA")
    assert not any(str(f) in ("server.py", "service.py", "connect.py") for f in package.files)
    command = shutil.which("henubci-mcp")
    assert command
    with tempfile.TemporaryDirectory(prefix="HenuBCI 演示 ") as root:
        for name in ("connect", "server", "service"):
            Path(root, name + ".py").write_text("raise RuntimeError('unexpected import')")
        for args in ([], ["--demo"]):
            await check(command, args, root)
    print("wheel", package.version, "OK · default and --demo")


if __name__ == "__main__":
    asyncio.run(main())
