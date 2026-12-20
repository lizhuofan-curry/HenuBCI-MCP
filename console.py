"""Local MCP client for inspecting tool calls without a language model."""
import asyncio,sys,json
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

labels={"diagnose_connection":"版本与连接诊断","get_task_full_context":"汇总任务与历史",
        "read_attachment_text":"附件文字","search_attachment_content":"搜索附件内容",
        "get_cache_status":"缓存使用情况","clear_preview_cache":"清理临时预览",
        "search_tasks":"筛选任务","compare_task_versions":"比较两个版本",
        "get_current_user":"当前成员","get_connection_status":"连接状态",
        "list_task_attachments":"任务与成果附件清单","preview_attachment":"临时预览附件",
        "download_attachment":"保存附件原件","get_my_dashboard":"个人概览","get_my_schedule":"本人课表","search_members":"搜索成员",
        "find_common_free_time":"共同空闲","list_tasks":"待办任务","get_task_detail":"任务详情与历史","get_task_attachment":"查看附件",
        "list_work_records":"工作记录","list_notifications":"消息中心"}

def params(name,demo):
    if demo:
        from test_local import cases
        return cases()[name]
    if name=="clear_preview_cache":
        return {"confirm":True} if input("清理本账号临时预览？输入 YES 确认：").strip()=="YES" else None
    if name=="search_tasks":
        fields = [("keyword","标题或正文"),("publisher","发布人"),("status","active/completed/cancelled"),
                  ("start","创建起日 YYYY-MM-DD"),("end","创建止日 YYYY-MM-DD"),("before","上页 nextBefore")]
        return {k:int(v) if k=="before" else v for k,label in fields if (v:=input(label+"（回车跳过）：").strip())}
    if name=="compare_task_versions":
        return dict(task_id=int(input("任务编号：")),kind=input("submission 成果 / round 轮次（默认成果）：") or "submission",
                    left_id=int(input("左侧 ID：")),right_id=int(input("右侧 ID：")))
    if name=="get_my_schedule":
        day=input("日期 YYYY-MM-DD（回车查今天）：").strip()
        return {"day":day} if day else {}
    if name=="search_members":return {"name":input("姓名：")}
    if name=="find_common_free_time":
        return {"day":input("日期 YYYY-MM-DD："),"member_ids":[int(x) for x in input("其他成员编号（用空格隔开）：").split()]}
    if name=="list_tasks":
        return {"section":input("todo 待交、due 即将截止、review 待验收（默认 todo）：") or "todo",
                "offset":int(input("偏移量（默认 0）：") or 0)}
    if name in ("read_attachment_text","search_attachment_content","get_task_full_context","get_task_detail","get_task_attachment","list_task_attachments","preview_attachment","download_attachment"):
        args={"task_id":int(input("任务编号："))}
        for key,label in [("round_id","轮次 ID（回车默认）"),("before","历史游标 nextBefore（回车首页）")]:
            value=input(label+"：").strip()
            if value: args[key]=int(value)
        if name in ("read_attachment_text","search_attachment_content"):
            args.update(file_id=input("附件 ID：").strip(),start=int(input("起始页或节（默认 1）：") or 1),
                        offset=int(input("节内偏移（默认 0）：") or 0),ocr=input("OCR auto/off/force（默认 auto）：") or "auto")
            if name=="search_attachment_content":
                args["keyword"]=input("搜索文字：")
        if name=="get_task_attachment":
            args.update(file_id=input("附件 ID：").strip(), page=int(input("PDF 页码（默认 1）：") or 1),
                        text_offset=int(input("文本偏移（默认 0）：") or 0))
        if name in ("preview_attachment","download_attachment"):
            args["file_id"]=input("附件 ID：").strip()
        if name=="download_attachment":
            if input("保存原件到本机，退出后仍保留？输入 YES 确认：").strip()!="YES":
                return None
            args["confirm_save"]=True
        return args
    if name=="list_notifications":return {"keyword":input("关键词（回车查最近消息）：")}
    return {}

async def main(demo):
    a=[str(Path(__file__).resolve().with_name("server.py"))]+(["--demo"] if demo else [])
    async with stdio_client(StdioServerParameters(command=sys.executable,args=a)) as (r,w), ClientSession(r,w) as client:
        await client.initialize()
        names=[t.name for t in (await client.list_tools()).tools]
        print("离线演示 · 全部为模拟数据" if demo else "本人查询 · 仅终端显示，不调用大模型")
        if "--diagnose" in sys.argv:
            result=await client.call_tool("diagnose_connection",{"client_tool_count":len(names)})
            print(json.dumps(result.structuredContent,ensure_ascii=False,indent=2) if not result.isError else result.content[0].text)
            return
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
            if name=="diagnose_connection": args={"client_tool_count":len(names)}
            if args is None: continue
            print("→",name,json.dumps(args,ensure_ascii=False))
            result=await client.call_tool(name,args)
            print("←",result.content[0].text if result.isError else json.dumps(result.structuredContent,ensure_ascii=False,indent=2))

            if not demo and not result.isError and name=="preview_attachment":
                import webbrowser
                if not webbrowser.open(result.structuredContent["result"]["uri"]):
                    print("请用上方 localPath 打开预览。")

if __name__=="__main__":
    asyncio.run(main("--demo" in sys.argv))
