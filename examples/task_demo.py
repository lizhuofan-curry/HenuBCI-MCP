"""Print a synthetic two-round task via a real, offline MCP stdio session."""
import asyncio
import sys
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    params = StdioServerParameters(command=sys.executable, args=[str(Path(__file__).resolve().parents[1] / "server.py"), "--demo"])
    async with stdio_client(params) as (r, w), ClientSession(r, w) as session:
        await session.initialize()

        async def read(tool, **args):
            response = await session.call_tool(tool, dict(task_id=7, **args))
            if response.isError or response.structuredContent["source"] != "模拟数据":
                raise RuntimeError("未能读取离线模拟数据")
            return response.structuredContent["result"]

        data = await read("get_task_detail")
        current = data["round"]
        print("HenuBCI 任务详情 · 离线模拟数据\n")
        print(f'{current["title"]} · 第 {current["number"]} 轮（ID {current["id"]}）')
        print("共同要求", current["description"])
        print("本人分工", current["myAssignment"])
        print("执行人员", "、".join(x["name"] for x in data["executors"]))
        for file in current["attachments"]:
            result = await read("get_task_attachment", file_id=file["id"])
            print("任务附件", file["name"], result["text"])
        print("\n历史提交与验收意见")
        while True:
            for s in data["submissions"]:
                state = {"returned":"退回", "approved":"通过", "pending":"待验收"}[s["status"]]
                print(f'第 {s["roundNumber"]} 轮 · 第 {s["version"]} 版 · {s["authorName"]} · {s["body"]}')
                print("  ", state, s["reviewer"], s["feedback"] or "未填写意见")
                for file in s["attachments"]:
                    print("   成果附件", file["name"])
            if data["nextBefore"] is None:
                break
            data = await read("get_task_detail", before=data["nextBefore"])
        selected = await read("get_task_detail", round_id=current["id"])
        if not selected["submissions"]:
            print("\n当前轮次尚未提交。上轮验收记录仅作历史保留。")


if __name__ == "__main__":
    asyncio.run(main())
