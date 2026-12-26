# 网站与 MCP 能力盘点

> [首页](../../README.md) / [文档总索引](../README.md)

基于 v0.9.0-rc.1 盘点基线：扫描 19 个页面、46 个路由文件、64 个显式 HTTP 方法，实际加载 43 个基础工具与 40 个任务模式附加工具。动态参数按模板计数，身份路由内部子路径不展开。映射按业务域人工标注，不能据此推断每个页面交互都已测试。

## 优先处理的差距

1. 任务编辑可分项调整要求、名单、截止时间、人数和交付方式。综合编辑支持更换要求附件及任务类型，分项执行前应重新读取最新状态。
2. 个人课表支持单门维护，支持整表预览和教务拉取，历史版本浏览仍在网站。
3. 小组周课表、图谱反馈和微信绑定仍有差距。授权与管理入口应单独评估，不将网页登录凭据交给模型。
4. 消息以任务通知为范围。未增加任意成员发信。组合只接受独立步骤，详见[业务操作](../workflows/BUSINESS.md)。

## 路由对照

| 路径 | 显式方法 | 所属业务域的覆盖范围 |
| --- | --- | --- |
| `/api/analytics-config` | GET | 网站专用，统计配置不进入模型 |
| `/api/auth/[...all]` | GET, POST | 登录与退出由本人在独立终端或浏览器处理 |
| `/api/availability/query` | POST | find_common_free_time、find_meeting_slots，未写入日历 |
| `/api/graph/feedback` | POST | 缺口，图谱查询、来源与反馈未接入 |
| `/api/graph` | GET | 缺口，图谱查询、来源与反馈未接入 |
| `/api/graph/sources/[key]` | GET | 缺口，图谱查询、来源与反馈未接入 |
| `/api/groups/[id]/leader` | POST | 小组目录、创建、改名、增删成员、转让和解散。小组周课表仍在网站 |
| `/api/groups/[id]/members/[studentId]` | DELETE | 小组目录、创建、改名、增删成员、转让和解散。小组周课表仍在网站 |
| `/api/groups/[id]/members` | POST | 小组目录、创建、改名、增删成员、转让和解散。小组周课表仍在网站 |
| `/api/groups/[id]` | PATCH, DELETE | 小组目录、创建、改名、增删成员、转让和解散。小组周课表仍在网站 |
| `/api/groups/[id]/schedule` | GET | 小组目录、创建、改名、增删成员、转让和解散。小组周课表仍在网站 |
| `/api/groups` | GET, POST | 小组目录、创建、改名、增删成员、转让和解散。小组周课表仍在网站 |
| `/api/guest-session` | POST, DELETE | 网站专用，访客禁止写入 |
| `/api/health` | GET | 诊断使用，非业务工具 |
| `/api/mcp/decision` | POST | 草稿、权限、历史与独立确认。模型不接触确认票据 |
| `/api/mcp/tasks` | POST | 草稿、权限、历史与独立确认。模型不接触确认票据 |
| `/api/my/courses/[id]` | PATCH, DELETE | get_week_schedule 与本人单门增改删，支持当学期整表替换 |
| `/api/my/courses` | GET, POST | get_week_schedule 与本人单门增改删，支持当学期整表替换 |
| `/api/my/henu-sync` | POST | 独立终端登录，拉取仅生成课表草稿 |
| `/api/my/schedule-import/confirm` | POST | 结构化批量导入与整表确认。原始文件和图片解析保留在网站 |
| `/api/my/schedule-import/image-ocr` | POST | 结构化批量导入与整表确认。原始文件和图片解析保留在网站 |
| `/api/my/schedule-import/image-preview` | POST | 结构化批量导入与整表确认。原始文件和图片解析保留在网站 |
| `/api/my/schedule-import/preview` | POST | 结构化批量导入与整表确认。原始文件和图片解析保留在网站 |
| `/api/my/schedule-import/template` | GET | 结构化批量导入与整表确认。原始文件和图片解析保留在网站 |
| `/api/my/schedule-import/text-preview` | POST | 结构化批量导入与整表确认。原始文件和图片解析保留在网站 |
| `/api/my/work/[id]` | GET, PATCH, DELETE, PUT | 本人工作记录读取与增改删，修改使用完整记录 |
| `/api/my/work` | POST | 本人工作记录读取与增改删，修改使用完整记录 |
| `/api/my/workbench` | GET | get_my_dashboard、list_tasks、简报和周报 |
| `/api/notifications` | GET, POST, DELETE | list_notifications、get_task_notifications、指定已读及删除已读。网站无自由发信接口 |
| `/api/notifications/search` | POST | list_notifications、get_task_notifications、指定已读及删除已读。网站无自由发信接口 |
| `/api/pdf-assets/[kind]/[name]` | GET | 网站渲染资源，MCP 使用本机预览与文本检索 |
| `/api/registration-stats` | GET | 网站专用，注册统计未接入 |
| `/api/students/[id]/schedule` | GET | search_members 与个人课表、工作记录。未开放任意成员历史遍历 |
| `/api/students/[id]/work` | GET | search_members 与个人课表、工作记录。未开放任意成员历史遍历 |
| `/api/students/[id]/work/tasks` | GET | search_members 与个人课表、工作记录。未开放任意成员历史遍历 |
| `/api/students` | GET | search_members 与个人课表、工作记录。未开放任意成员历史遍历 |
| `/api/task-files/[id]` | DELETE, GET | 附件读取与本人选择上传。支持本人未关联附件分页清单和逐份清理 |
| `/api/task-files` | GET, POST | 附件读取与本人选择上传。支持本人未关联附件分页清单和逐份清理 |
| `/api/task-options` | GET | 任务选项由网站解析，客户端无完整选项管理 |
| `/api/tasks/[id]` | GET, POST | 清单、检索、快照和任务预览。支持综合编辑，不支持同一任务多次组合 |
| `/api/tasks/[id]/snapshot` | GET | 清单、检索、快照和任务预览。支持综合编辑，不支持同一任务多次组合 |
| `/api/tasks` | GET, POST | 清单、检索、快照和任务预览。支持综合编辑，不支持同一任务多次组合 |
| `/api/tasks/search` | GET | 清单、检索、快照和任务预览。支持综合编辑，不支持同一任务多次组合 |
| `/api/wechat-reminders` | GET, POST | 网站专用，微信绑定和推送开关未接入 |
| `/mcp/confirm/[id]` | GET, POST | 草稿、权限、历史与独立确认。模型不接触确认票据 |
| `/mcp/files` | GET, POST | 草稿、权限、历史与独立确认。模型不接触确认票据 |

## 网站页面

`/` · `/availability` · `/dashboard` · `/graph` · `/groups` · `/groups/[id]` · `/login` · `/members` · `/my-schedule` · `/my-schedule/history` · `/my-schedule/history/[versionId]` · `/my-schedule/import` · `/my-schedule/import/image` · `/notifications` · `/register` · `/registration` · `/tasks` · `/tasks/[id]` · `/tasks/new`

## 基础工具

`check_watched_tasks` · `clear_preview_cache` · `compare_attachments` · `compare_task_versions` · `diagnose_connection` · `download_attachment` · `find_common_free_time` · `find_meeting_slots` · `get_cache_status` · `get_connection_status` · `get_current_user` · `get_daily_briefing` · `get_deadline_overview` · `get_my_dashboard` · `get_my_schedule` · `get_personal_briefing` · `get_task_attachment` · `get_task_calendar` · `get_task_changes` · `get_task_detail` · `get_task_full_context` · `get_task_notifications` · `get_task_progress` · `get_task_timeline` · `get_watch_history` · `get_week_schedule` · `get_weekly_activity` · `get_work_history` · `get_work_record_detail` · `list_notifications` · `list_task_attachments` · `list_tasks` · `list_watched_tasks` · `list_work_records` · `plan_task_slots` · `preview_attachment` · `read_attachment_text` · `search_all_attachments` · `search_attachment_content` · `search_members` · `search_tasks` · `unwatch_task` · `watch_task`

## 任务模式新增入口

`get_my_permissions` · `get_operation_history` · `get_operation_preview` · `get_operation_status` · `get_task_actions` · `list_pending_operations` · `list_project_groups` · `list_unbound_attachments` · `pair_confirmation_client` · `prepare_assign_task` · `prepare_attachment_upload` · `prepare_cancel_task` · `prepare_change_deadline` · `prepare_change_delivery` · `prepare_claim_task` · `prepare_close_claims` · `prepare_complete_task` · `prepare_create_course` · `prepare_create_task` · `prepare_create_work` · `prepare_delete_course` · `prepare_delete_notifications` · `prepare_delete_work` · `prepare_edit_task` · `prepare_group_change` · `prepare_read_notifications` · `prepare_reopen_task` · `prepare_replace_task` · `prepare_review_result` · `prepare_schedule_import` · `prepare_set_capacity` · `prepare_submit_result` · `prepare_update_course` · `prepare_update_work` · `prepare_workflow` · `request_attachment_cleanup` · `request_attachment_upload` · `request_henu_sync` · `request_task_confirmation` · `wait_operation_result`
