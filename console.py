"""Local MCP client for inspecting tool calls without a language model."""
import asyncio,sys,json
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

labels={"get_my_dashboard":"个人概览","get_my_schedule":"本人课表","search_members":"搜索成员",
        "find_common_free_time":"共同空闲","list_tasks":"待办任务","get_task_detail":"任务摘要",
        "list_work_records":"工作记录","list_notifications":"消息中心"}

def params(name,demo):
    if demo:
        from test_local import cases
        return cases()[name]
    if name=="get_my_schedule":
        day=input("日期 YYYY-MM-DD（回车查今天）：").strip()
        return {"day":day} if day else {}
    if name=="search_members":return {"name":input("姓名：")}
    if name=="find_common_free_time":
        return {"day":input("日期 YYYY-MM-DD："),"member_ids":[int(x) for x in input("其他成员编号（用空格隔开）：").split()]}
    if name in ("list_tasks","get_task_detail"):
        args={"section":input("todo 待交、due 即将截止、review 待验收（默认 todo）：") or "todo",
              "offset":int(input("偏移量（默认 0）：") or 0)}
        if name=="get_task_detail":args["task_id"]=int(input("任务编号："))
        return args
    if name=="list_notifications":return {"keyword":input("关键词（回车查最近消息）：")}
    return {}

async def main(demo):
    a=[str(Path(__file__).resolve().with_name("server.py"))]+(["--demo"] if demo else [])
    async with stdio_client(StdioServerParameters(command=sys.executable,args=a)) as (r,w), ClientSession(r,w) as client:
        await client.initialize()
        names=[t.name for t in (await client.list_tools()).tools]
        print("离线演示 · 全部为模拟数据" if demo else "本人查询 · 仅终端显示，不调用大模型")
        queue=names.copy() if demo else []
        while True:
            if demo:
                if not queue:break
                name=queue.pop(0)
            else:
                for i,n in enumerate(names,1): print(i,labels[n])
                k=input("选择编号，回车退出：").strip()
                if not k:break
                if k not in [str(i) for i in range(1,len(names)+1)]:continue
                name=names[int(k)-1]
            try: args=params(name,demo)
            except ValueError:
                print("请填写有效编号。");continue
            print("→",name,json.dumps(args,ensure_ascii=False))
            result=await client.call_tool(name,args)
            print("←",result.content[0].text if result.isError else json.dumps(result.structuredContent,ensure_ascii=False,indent=2))

if __name__=="__main__":
    asyncio.run(main("--demo" in sys.argv))
