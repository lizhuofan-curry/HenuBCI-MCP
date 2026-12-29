"""Only these names may cross the general HTTP gateway or its stdio bridge."""
from henubci_mcp.queries.library import LIBRARY

BASIC = frozenset({"get_my_task_summary", "get_today_courses"})
LEGACY_DRAFT = frozenset({"find_executor", "prepare_task", "get_task_receipt"})
QUERIES = frozenset("""
get_my_dashboard search_members get_my_schedule find_common_free_time list_tasks
get_task_detail list_task_attachments get_week_schedule get_task_calendar
find_meeting_slots plan_task_slots get_work_record_detail get_work_history
get_weekly_activity list_work_records list_notifications search_tasks
get_task_full_context compare_task_versions get_daily_briefing get_deadline_overview
get_task_notifications get_task_progress get_task_timeline generate_activity_report
list_project_groups list_unbound_attachments get_my_permissions get_delivery_plan get_task_actions
""".split())
PROPOSALS = frozenset("""
prepare_group_change prepare_schedule_import prepare_replace_task
prepare_create_work prepare_update_work prepare_delete_work
prepare_create_course prepare_update_course prepare_delete_course
prepare_read_notifications prepare_delete_notifications prepare_workflow
prepare_create_task prepare_assign_task prepare_submit_result prepare_review_result
prepare_complete_task prepare_reopen_task prepare_edit_task prepare_change_deadline
prepare_change_delivery prepare_set_capacity prepare_cancel_task prepare_claim_task
prepare_close_claims
""".split())
RECEIPTS = frozenset({"get_operation_preview", "get_operation_status"})
EXTRA = PROPOSALS | RECEIPTS | {"prepare_attachment_upload"}
CHAT_TOOLS = RECEIPTS | {"prepare_create_task", "decide_operation_in_chat", "wait_operation_result"}
SUPPORTED = frozenset(LIBRARY) | CHAT_TOOLS | BASIC | LEGACY_DRAFT | QUERIES | EXTRA
