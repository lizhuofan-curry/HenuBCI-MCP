"""Public names shared by CLI, profile discovery and help. No credentials or I/O."""

EXTRA = {
    "knowledge": "search_knowledge",
    "report": "generate_activity_report",
    "me": "get_current_user",
    "dashboard": "get_my_dashboard",
    "day": "get_my_schedule",
    "free": "find_common_free_time",
    "attachments": "list_task_attachments",
    "open-file": "preview_attachment",
    "download": "download_attachment",
    "attachment": "get_task_attachment",
    "calendar": "get_task_calendar",
    "meeting": "find_meeting_slots",
    "plan": "plan_task_slots",
    "work-detail": "get_work_record_detail",
    "work-history": "get_work_history",
    "records": "list_work_records",
    "notifications": "list_notifications",
    "cache": "get_cache_status",
    "clear-cache": "clear_preview_cache",
    "find": "search_tasks",
    "context": "get_task_full_context",
    "versions": "compare_task_versions",
    "read": "read_attachment_text",
    "find-text": "search_attachment_content",
    "watch": "watch_task",
    "unwatch": "unwatch_task",
    "watching": "list_watched_tasks",
    "check": "check_watched_tasks",
    "watch-history": "get_watch_history",
    "briefing": "get_daily_briefing",
    "deadlines": "get_deadline_overview",
    "notices": "get_task_notifications",
    "progress": "get_task_progress",
    "timeline": "get_task_timeline",
    "changes": "get_task_changes",
    "compare-files": "compare_attachments",
}

BUSINESS = {
    "work-add": "prepare_create_work",
    "work-edit": "prepare_update_work",
    "work-delete": "prepare_delete_work",
    "course-add": "prepare_create_course",
    "course-edit": "prepare_update_course",
    "course-delete": "prepare_delete_course",
    "read-notices": "prepare_read_notifications",
    "delete-notices": "prepare_delete_notifications",
    "workflow": "prepare_workflow",
}

COMMANDS = {
    **EXTRA,
    "groups": "list_project_groups",
    "group": "prepare_group_change",
    "import-schedule": "prepare_schedule_import",
    "replace": "prepare_replace_task",
    "files": "list_unbound_attachments",
    "cleanup-file": "清理本人的一份未关联附件",
    "henu-sync": "独立终端拉取教务课表并生成整表草稿",
    **BUSINESS,
    "edit": "prepare_edit_task",
    "deadline": "prepare_change_deadline",
    "delivery": "prepare_change_delivery",
    "capacity": "prepare_set_capacity",
    "claim": "prepare_claim_task",
    "close-claims": "prepare_close_claims",
    "cancel": "prepare_cancel_task",
    "pending": "list_pending_operations",
    "history": "get_operation_history",
    "wait": "wait_operation_result",
    "pair": "配对当前可信 AI 客户端",
    "decide": "独立登录并确认一项草稿",
    "chat-decide": "decide_operation_in_chat",
    "decline": "拒绝一项草稿",
    "doctor": "diagnose_connection",
    "permissions": "get_my_permissions",
    "handoff": "get_delivery_plan",
    "actions": "get_task_actions",
    "create": "prepare_create_task",
    "assign": "prepare_assign_task",
    "submit": "prepare_submit_result",
    "review": "prepare_review_result",
    "complete": "prepare_complete_task",
    "reopen": "prepare_reopen_task",
    "upload": "prepare_attachment_upload",
    "preview": "get_operation_preview",
    "result": "get_operation_status",
    "status": "get_connection_status",
    "tasks": "list_tasks",
    "task": "get_task_detail",
    "today": "get_personal_briefing",
    "weekly": "get_weekly_activity",
    "schedule": "get_week_schedule",
    "search": "search_all_attachments",
    "members": "search_members",
    "metrics": "查看本机工具调用频率与错误统计",
}


# These operations can affect the local filesystem or the comparison baseline.
LOCAL_EFFECTS = frozenset({
    "preview_attachment", "download_attachment", "clear_preview_cache", "watch_task",
    "unwatch_task", "check_watched_tasks", "get_task_changes",
})
COMMON = {"get_connection_status", "diagnose_connection"}
PROFILES = {
    "daily": COMMON | {
        "search_members", "get_personal_briefing", "get_week_schedule", "list_tasks",
        "get_task_detail", "get_deadline_overview", "find_meeting_slots",
        "list_notifications", "get_weekly_activity", "search_all_attachments",
    },
    "meeting": COMMON | {
        "search_members", "find_common_free_time", "find_meeting_slots",
        "get_week_schedule", "list_tasks", "get_deadline_overview", "get_task_detail",
    },
    "evidence": COMMON | {
        "search_tasks", "get_task_full_context", "list_task_attachments",
        "search_all_attachments", "read_attachment_text", "compare_attachments",
        "get_task_timeline", "get_task_progress", "get_weekly_activity",
    },
    "delivery": COMMON | {
        "get_delivery_plan", "get_confirmation_status", "disconnect_confirmation_client",
        "get_my_permissions", "get_task_actions", "list_tasks", "get_task_detail",
        "list_task_attachments", "prepare_submit_result", "prepare_review_result",
        "get_operation_preview", "list_pending_operations", "get_operation_status",
        "wait_operation_result", "pair_confirmation_client", "request_task_confirmation",
    },
}


QUERIES = {
    "research": ("指定任务知识检索、引用定位和复核", {
        "search_knowledge", "get_task_detail", "read_attachment_text", "compare_task_versions",
        "search_tasks", "get_task_timeline", "list_task_attachments",
    }),
    "reports": ("个人周月报及指定任务协作汇总", {
        "generate_activity_report", "get_work_history", "get_task_full_context", "get_task_timeline",
        "get_weekly_activity", "get_personal_briefing",
    }),
    "daily": ("今日简报、周报、课表和待办", PROFILES["daily"]),
    "meeting": ("成员、共同空闲、组会建议，默认净时长", PROFILES["meeting"]),
    "evidence": ("跨轮任务、附件全文、时间线和验收依据", PROFILES["evidence"]),
    "calendar": ("个人课表、截止日和排期", {
        "get_current_user", "get_my_schedule", "get_week_schedule", "list_tasks",
        "get_task_calendar", "get_deadline_overview", "plan_task_slots",
    }),
    "records": ("工作台、工作记录、个人消息、每日简报", {
        "get_my_dashboard", "get_current_user", "get_work_record_detail", "get_work_history", "list_work_records",
        "get_weekly_activity", "get_daily_briefing", "list_notifications", "get_task_notifications",
    }),
    "files": ("附件、版本、预览与本地保存，仅明确要求才下载或清理", {
        "get_task_detail", "list_task_attachments", "get_task_attachment", "preview_attachment",
        "download_attachment", "get_cache_status", "clear_preview_cache", "compare_task_versions",
        "read_attachment_text", "search_attachment_content", "search_all_attachments", "compare_attachments",
    }),
    "watch": ("关注与变化追踪，基线和关注保存在本机", {
        "list_tasks", "watch_task", "unwatch_task", "list_watched_tasks",
        "check_watched_tasks", "get_watch_history", "get_task_changes", "get_task_progress",
    }),
}

RECEIPTS = {
    "get_confirmation_status", "disconnect_confirmation_client",
    "get_my_permissions", "get_operation_preview", "get_operation_status",
    "wait_operation_result", "pair_confirmation_client", "request_task_confirmation",
    "list_pending_operations", "decide_operation_in_chat",
}
TASKS = {
    "workflow": ("从当前轮权限到分工、提交、验收与回执", RECEIPTS | {
        "get_delivery_plan", "get_task_actions", "get_task_detail", "prepare_assign_task",
        "prepare_submit_result", "prepare_review_result", "prepare_claim_task", "prepare_workflow",
    }),
    "delivery": ("既有任务的提交和验收", PROFILES["delivery"]),
    "assign": ("布置、分配和小组管理", RECEIPTS | {
        "search_members", "list_project_groups", "get_task_actions", "get_task_detail",
        "prepare_create_task", "prepare_assign_task", "prepare_group_change",
    }),
    "manage": ("任务编辑、领取、重开、结束与组合操作", RECEIPTS | {
        "get_task_actions", "get_task_detail", "prepare_edit_task", "prepare_replace_task",
        "prepare_change_deadline", "prepare_change_delivery", "prepare_set_capacity",
        "prepare_complete_task", "prepare_reopen_task", "prepare_cancel_task",
        "prepare_claim_task", "prepare_close_claims", "prepare_workflow",
    }),
    "personal": ("本人工作记录、消息、课表维护与教务预览", RECEIPTS | {
        "list_work_records", "list_notifications", "get_week_schedule",
        "prepare_create_work", "prepare_update_work", "prepare_delete_work",
        "prepare_create_course", "prepare_update_course", "prepare_delete_course",
        "prepare_read_notifications", "prepare_delete_notifications",
        "prepare_schedule_import", "request_henu_sync",
    }),
    "uploads": ("本人选择文件、核对上传与清理", RECEIPTS | {
        "list_unbound_attachments", "prepare_attachment_upload",
        "request_attachment_upload", "request_attachment_cleanup",
    }),
    "receipts": ("核对草稿、原回执和历史", RECEIPTS | {"get_operation_history"}),
}


# Keep the full local query and draft surface without registering any form,
# pairing or credential channel. Only receipt polling needs the interactive module.
TASKS["chat"] = (
    "查询、对话摘要与原回执，不使用卡片或配对",
    set().union(*(tools for _, tools in QUERIES.values())) |
    {name for _, tools in TASKS.values() for name in tools if name.startswith((
        "prepare_", "get_operation_", "list_", "wait_operation_", "decide_operation_"
    ))} | {"get_my_permissions", "get_delivery_plan", "get_task_actions"},
)


def known_tools():
    return COMMON.union(
        *(tools for _, tools in QUERIES.values()),
        *(tools for _, tools in TASKS.values()),
    )


def groups_for(tasks):
    return {"home": ("收起分组，保留基础入口", set()), **QUERIES, **(TASKS if tasks else {})}


PROFILE_HELP = "固定分组，多个名称用逗号连接。基础组 " + ", ".join(QUERIES) + "。需 --tasks 的组 " + ", ".join(TASKS)


def selected(profile, tasks):
    if profile is None:
        return None
    names = profile.split(",")
    if not all(name in QUERIES or name in TASKS for name in names):
        raise ValueError(PROFILE_HELP)
    if tasks != any(name in TASKS for name in names):
        raise ValueError("含任务分组时须显式搭配 --tasks，仅有基础分组时请移除 --tasks。")
    groups = groups_for(tasks)
    return COMMON.union(*(groups[name][1] for name in names))
