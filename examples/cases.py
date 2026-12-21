from datetime import timedelta
from service import today
from examples.demo import FILE, SECOND, RESULT

def cases():
    ref={"task_id":7,"file_id":FILE}
    return {"search_knowledge":{"keyword":"实验","task_ids":[7]},
      "generate_activity_report":{"period":"month","task_ids":[7]},"get_daily_briefing":{}, "get_deadline_overview":{}, "get_task_timeline":{"task_id":7},
      "get_task_progress":{"task_id":7},"get_task_changes":{"task_id":7},
      "get_task_notifications":{"task_id":7},"search_all_attachments":{"task_ids":[7,9],"keyword":"实验"},
      "compare_attachments":{"left":ref,"right":{"task_id":9,"file_id":SECOND}},
      "get_work_history":{"start":str(today()),"end":str(today())},
      "get_work_record_detail":{"work_id":5},"get_week_schedule":{"week":1},
      "get_task_calendar":{},"get_weekly_activity":{"task_ids":[7]},
      "find_meeting_slots":{"member_ids":[2]},"plan_task_slots":{"task_ids":[7]},
      "diagnose_connection":{"client_tool_count":45}, "get_task_full_context":{"task_id":7},
      "search_tasks":{"keyword":"周报"}, "compare_task_versions":{"task_id":7,"left_id":1,"right_id":4},
      "read_attachment_text":{"task_id":7,"file_id":FILE},
      "search_attachment_content":{"task_id":7,"file_id":FILE,"keyword":"表格"},
      "get_cache_status":{}, "clear_preview_cache":{"confirm":True},
      "get_connection_status":{}, "get_current_user":{}, "list_task_attachments":{"task_id":7},
      "preview_attachment":{"task_id":7,"file_id":FILE},
      "download_attachment":{"task_id":7,"file_id":RESULT,"confirm_save":True},
      "get_my_dashboard":{}, "get_my_schedule":{"day":str(today())},
      "search_members":{"name":"测试"},"find_common_free_time":{"day":str(today()),"member_ids":[2]},
      "list_tasks":{}, "get_task_detail":{"task_id":7}, "get_task_attachment":{"task_id":7,"file_id":FILE}, "list_work_records":{},
      "list_notifications":{"unread":True},
      "watch_task":{"task_id":7,"confirm":True},"list_watched_tasks":{},
      "check_watched_tasks":{},"get_watch_history":{"task_id":7},
      "get_personal_briefing":{},"unwatch_task":{"task_id":7,"confirm":True}}
