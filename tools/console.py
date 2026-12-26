"""Local MCP client for inspecting tool calls without a language model."""

import asyncio, sys, json
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

labels = {
    "search_knowledge": "🔎 知识检索与引用",
    "generate_activity_report": "📊 个人及协作报告",
    "get_week_schedule": "📚 教学周课表",
    "get_task_calendar": "📅 任务日历",
    "find_meeting_slots": "👥 组会推荐",
    "plan_task_slots": "🗓️ 个人任务排期",
    "get_work_record_detail": "📝 工作记录详情",
    "get_work_history": "📈 工作历史",
    "get_weekly_activity": "📑 个人周报草稿",
    "watch_task": "关注任务",
    "unwatch_task": "取消关注并删除关注历史",
    "list_watched_tasks": "关注列表",
    "check_watched_tasks": "检查关注变化",
    "get_watch_history": "关注历史",
    "get_personal_briefing": "含关注变化的个人简报",
    "get_daily_briefing": "每日简报",
    "get_deadline_overview": "截止事项",
    "get_task_progress": "轮次进度",
    "get_task_timeline": "任务时间线",
    "get_task_notifications": "分类通知",
    "get_task_changes": "变化追踪",
    "search_all_attachments": "跨任务检索",
    "compare_attachments": "附件文字对比",
    "diagnose_connection": "版本与连接诊断",
    "get_task_full_context": "汇总任务与历史",
    "read_attachment_text": "附件文字",
    "search_attachment_content": "搜索附件内容",
    "get_cache_status": "缓存使用情况",
    "clear_preview_cache": "清理临时预览",
    "search_tasks": "筛选任务",
    "compare_task_versions": "比较两个版本",
    "get_current_user": "当前成员",
    "get_connection_status": "连接状态",
    "list_task_attachments": "任务与成果附件清单",
    "preview_attachment": "临时预览附件",
    "download_attachment": "保存附件原件",
    "get_my_dashboard": "个人概览",
    "get_my_schedule": "本人课表",
    "search_members": "搜索成员",
    "find_common_free_time": "共同空闲",
    "list_tasks": "待办任务",
    "get_task_detail": "任务详情与历史",
    "get_task_attachment": "查看附件",
    "list_work_records": "工作记录",
    "list_notifications": "消息中心",
}


def params(name, demo):
    if demo:
        from examples.cases import cases

        return cases()[name]
    if name == "get_work_record_detail":
        return {"work_id": int(input("本人工作记录编号："))}
    if name == "get_week_schedule":
        value = input("教学周（回车本周）：")
        return {"week": int(value)} if value else {}
    if name == "get_work_history":
        return dict(start=input("起日 YYYY-MM-DD："), end=input("止日 YYYY-MM-DD："),
                    cursor=input("续查 nextCursor（首页留空）："))
    if name == "search_knowledge":
        return dict(keyword=input("检索词："), task_ids=list(map(int,input("指定任务编号，最多3项：").split())),
                    cursor=input("续查游标，首页留空：").strip() or None)
    if name == "generate_activity_report":
        return dict(period=input("week 周报 / month 月报：") or "week",
                    audience=input("personal 个人 / team 指定任务汇总：") or "personal",
                    day=input("日期 YYYY-MM-DD，留空今天：") or None,
                    task_ids=list(map(int,input("任务编号，空格分隔，最多3项：").split())) or None)
    if name == "get_weekly_activity":
        args = {}
        if value := input("周内日期 YYYY-MM-DD（回车本周）："):
            args["day"] = value
        if ids := input("任务编号（最多3项，空格分隔，留空仅工作记录）：").split():
            args["task_ids"] = list(map(int, ids))
        return args
    if name in ("get_task_calendar", "plan_task_slots", "find_meeting_slots"):
        args = {"days": int(input("天数（默认7）：") or 7)}
        if value := input("起日 YYYY-MM-DD（回车今天）："):
            args["start"] = value
        if name == "get_task_calendar":
            args["offset"] = int(input("偏移量（默认0）：") or 0)
        else:
            members = name == "find_meeting_slots"
            prompt = "其他成员编号" if members else "任务编号"
            args["member_ids" if members else "task_ids"] = list(map(int, input(prompt + "（空格分隔）：").split()))
            args["minutes"] = int(input("分钟数（默认60）：") or 60)
        return args
    if name in ("watch_task", "unwatch_task", "get_watch_history"):
        args = {"task_id": int(input("任务编号："))}
        if name != "get_watch_history":
            if input(labels[name] + "，确认请输入 YES：") != "YES":
                return None
            args["confirm"] = True
        return args
    if name in ("check_watched_tasks", "get_personal_briefing"):
        args = {"offset": int(input("偏移量（回车首页）：") or 0)}
        if name == "check_watched_tasks":
            args["advance"] = input("更新基线并记录本次变化？输入 YES 确认：") == "YES"
        return args
    if name == "get_daily_briefing":
        ids = input("附带比较的任务编号（最多3个，空格分隔，回车跳过）：").split()
        return {"task_ids": list(map(int, ids))} if ids else {}
    if name in ("get_task_changes", "get_task_timeline", "get_task_progress"):
        args = {"task_id": int(input("任务编号："))}
        if name == "get_task_changes":
            args["advance"] = input("保存本次摘要作为下次基线？Y/n：").lower() != "n"
        else:
            if name == "get_task_progress":
                if v := input("轮次 ID（回车当前）："):
                    args["round_id"] = int(v)
            if v := input("历史游标 nextBefore（回车首页）："):
                args["before"] = int(v)
        return args
    if name == "get_deadline_overview":
        return dict(
            days=int(input("未来天数 1–31（默认7）：") or 7), offset=int(input("偏移（默认0）：") or 0)
        )
    if name == "get_task_notifications":
        args = {
            "unread": input("仅未读？y/N：").lower() == "y",
            "grouped": input("按任务分组？y/N：").lower() == "y",
        }
        args["category"] = input("类别 all/assignment/submission/review/other（默认 all）：") or "all"
        if v := input("任务编号（回车全部）："):
            args["task_id"] = int(v)
        if v := input("消息游标 nextBefore（回车首页）："):
            args["before"] = int(v)
        return args
    if name == "search_all_attachments":
        ids = input("空格分隔任务编号，全部可见任务请输入 ALL：").strip()
        args = dict(keyword=input("关键词："), ocr=input("OCR off/auto/force（默认 off）：") or "off")
        if ids == "ALL":
            args["all_tasks"] = True
            if v := input("before_task（回车首页）："):
                args["before_task"] = int(v)
        else:
            args["task_ids"] = [int(v) for v in ids.split()]
        if v := input("续查 cursor（回车首页）："):
            args["cursor"] = v
        return args
    if name == "compare_attachments":
        args = {}
        for side, label in [("left", "原版"), ("right", "新版")]:
            ref = {"task_id": int(input(label + "任务编号：")), "file_id": input("附件 ID：").strip()}
            if v := input("轮次 ID（可空）："):
                ref["round_id"] = int(v)
            if v := input("成果游标 before（可空）："):
                ref["before"] = int(v)
            args[side] = ref
        args["ocr"] = input("OCR off/auto/force（默认 off）：") or "off"
        return args
    if name == "clear_preview_cache":
        return (
            {"confirm": True} if input("清理本账号临时预览？输入 YES 确认：").strip() == "YES" else None
        )
    if name == "search_tasks":
        fields = [
            ("keyword", "标题或正文"),
            ("publisher", "发布人"),
            ("status", "active/completed/cancelled"),
            ("start", "创建起日 YYYY-MM-DD"),
            ("end", "创建止日 YYYY-MM-DD"),
            ("before", "上页 nextBefore"),
        ]
        return {
            k: int(v) if k == "before" else v
            for k, label in fields
            if (v := input(label + "（回车跳过）：").strip())
        }
    if name == "compare_task_versions":
        return dict(
            task_id=int(input("任务编号：")),
            kind=input("submission 成果 / round 轮次（默认成果）：") or "submission",
            left_id=int(input("左侧 ID：")),
            right_id=int(input("右侧 ID：")),
        )
    if name == "get_my_schedule":
        day = input("日期 YYYY-MM-DD（回车查今天）：").strip()
        return {"day": day} if day else {}
    if name == "search_members":
        return {"name": input("姓名：")}
    if name == "find_common_free_time":
        return {
            "day": input("日期 YYYY-MM-DD："),
            "member_ids": [int(x) for x in input("其他成员编号（用空格隔开）：").split()],
        }
    if name == "list_tasks":
        return {
            "section": input("todo 待交、due 即将截止、review 待验收（默认 todo）：") or "todo",
            "offset": int(input("偏移量（默认 0）：") or 0),
        }
    if name in (
        "read_attachment_text",
        "search_attachment_content",
        "get_task_full_context",
        "get_task_detail",
        "get_task_attachment",
        "list_task_attachments",
        "preview_attachment",
        "download_attachment",
    ):
        args = {"task_id": int(input("任务编号："))}
        for key, label in [
            ("round_id", "轮次 ID（回车默认）"),
            ("before", "历史游标 nextBefore（回车首页）"),
        ]:
            value = input(label + "：").strip()
            if value:
                args[key] = int(value)
        if name in ("read_attachment_text", "search_attachment_content"):
            args.update(
                file_id=input("附件 ID：").strip(),
                start=int(input("起始页或节（默认 1）：") or 1),
                offset=int(input("节内偏移（默认 0）：") or 0),
                ocr=input("OCR auto/off/force（默认 auto）：") or "auto",
            )
            if name == "search_attachment_content":
                args["keyword"] = input("搜索文字：")
        if name == "get_task_attachment":
            args.update(
                file_id=input("附件 ID：").strip(),
                page=int(input("PDF 页码（默认 1）：") or 1),
                text_offset=int(input("文本偏移（默认 0）：") or 0),
            )
        if name in ("preview_attachment", "download_attachment"):
            args["file_id"] = input("附件 ID：").strip()
        if name == "download_attachment":
            if input("保存原件到本机，退出后仍保留？输入 YES 确认：").strip() != "YES":
                return None
            args["confirm_save"] = True
        return args
    if name == "list_notifications":
        return {"keyword": input("关键词（回车查最近消息）：")}
    return {}


async def main(demo, interactive=False):
    a = [str(Path(__file__).resolve().parents[1] / "server.py")] + (["--demo"] if demo else [])
    async with (
        stdio_client(StdioServerParameters(command=sys.executable, args=a)) as (r, w),
        ClientSession(r, w) as client,
    ):
        await client.initialize()
        names = [t.name for t in (await client.list_tools()).tools]
        print("离线演示 · 全部为模拟数据" if demo else "本人查询 · 仅终端显示，不调用大模型")
        if "--diagnose" in sys.argv:
            result = await client.call_tool("diagnose_connection", {"client_tool_count": len(names)})
            print(
                json.dumps(result.structuredContent, ensure_ascii=False, indent=2)
                if not result.isError
                else result.content[0].text
            )
            if result.isError:
                raise SystemExit(1)
            return
        automatic = demo and not interactive
        queue = names.copy() if automatic else []
        while True:
            if automatic:
                if not queue:
                    break
                name = queue.pop(0)
            else:
                for i, n in enumerate(names, 1):
                    print(i, labels[n])
                k = input("选择编号，回车退出：").strip()
                if not k:
                    break
                if k not in [str(i) for i in range(1, len(names) + 1)]:
                    continue
                name = names[int(k) - 1]
            try:
                args = params(name, automatic)
            except ValueError:
                print("请填写有效编号。")
                continue
            if name == "diagnose_connection":
                args = {"client_tool_count": len(names)}
            if args is None:
                continue
            print("→", name, json.dumps(args, ensure_ascii=False))
            result = await client.call_tool(name, args)
            print(
                "←",
                result.content[0].text
                if result.isError
                else json.dumps(result.structuredContent, ensure_ascii=False, indent=2),
            )

            if not demo and not result.isError and name == "preview_attachment":
                import webbrowser

                if not webbrowser.open(result.structuredContent["result"]["uri"]):
                    print("请用上方 localPath 打开预览。")


if __name__ == "__main__":
    asyncio.run(main("--demo" in sys.argv))
