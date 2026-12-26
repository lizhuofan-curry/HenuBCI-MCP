# 个人业务与组合操作

> [首页](../../README.md) / [文档总索引](../README.md)

[任务确认及安装](TASKS.md#approval) · [网站能力差距](../architecture/CAPABILITIES.md)

使用配套测试站和同一版登录程序，在任务模式下检查 `get_my_permissions`。应返回 `personalWrites` 和 `workflowLimit`。若站点缺少这些能力，请停止，切勿改调网站写接口。默认 45 项工具不含下表入口。

## 在 AI 客户端里使用

- “查我这周的工作记录，按今天的进度草拟一条记录。先给我看完整内容和可见范围。”
- “找出我刚才看过的三条未读通知，列出编号和摘要，生成标记已读预览。”
- “预览把我的模拟课程从周一移到周二，保留原来的周次、教室、备注和颜色。”
- “把这两项独立任务分配给我选的成员。先核对各自原名单和新名单，再给一份组合预览。”

`prepare_*` 只创建待确认草稿，草稿会发送到所连接的站点。请先核对来源、账号、字段变化、名单和通知范围。只有 `get_operation_status` 返回 `done` 才表示提交成功。

## 确认方式

- 默认执行 `./launchers/henubci.command pair`，在独立终端核对身份并配对同一客户端。有效 15 分钟，表单需本人填写操作编号末 6 位并勾选。切勿向聊天发送配对码或密码。
- 本人可以在独立终端选择 `./launchers/henubci.command pair --quick`。只对**单独新增工作记录、单独标记已读**省略末 6 位，仍展示完整预览并由本人勾选。客户端或模型不能通过工具参数开启。工作记录按网站规则可能对其他成员可见。
- 表单取消、字段缺失、编号为空或不匹配、未勾选均不执行。先查原回执。仍为 `pending` 时，可再次核对原草稿，也可在终端独立登录后执行 `./launchers/henubci.command decide "$OPERATION_ID"`。拒绝使用 `decline`，会作废草稿。内容过长时请在终端或浏览器核对。
- 只有完全可信、不会自动填写表单的客户端才适合配对。无法保证客户端行为时，请使用独立终端或浏览器。

## 工具和命令

| MCP 工具 | 终端子命令 | 边界 |
| --- | --- | --- |
| `prepare_create_work` | `work-add --record JSON` | 本人新增 |
| `prepare_update_work` | `work-edit ID --record JSON` | 核对修订号和原记录，完整替换 |
| `prepare_delete_work` | `work-delete ID` | 限本人所有 |
| `prepare_create_course` | `course-add --course JSON` | 检查学期、教学周、节次、重复及重叠 |
| `prepare_update_course` | `course-edit ID --course JSON` | 完整替换，先查 get_week_schedule |
| `prepare_delete_course` | `course-delete ID` | 限本人单门课程 |
| `prepare_read_notifications` | `read-notices ID ...` | 本人指定的 1 至 50 条消息 |
| `prepare_delete_notifications` | `delete-notices ID ...` | 仅本人已读，混入未读或越权整组拒绝 |
| `prepare_workflow` | `workflow --steps JSON` | 2 至 8 个独立步骤，整组一次核对 |

下列为虚构数据，仅供隔离测试。记录状态可选 active、paused、completed。课程星期一为 1，weeks 表示实际教学周，更新时复制原记录中仍需保留的 teacher、location、note、color。

```sh
./launchers/henubci.command work-add --record '{"title":"模拟核对","description":"已检查 2 项","status":"completed"}'
./launchers/henubci.command course-add --course '{"semester_id":1,"name":"示例课","weekday":1,"start_period":1,"end_period":2,"weeks":[1,3]}'
./launchers/henubci.command read-notices 8 9
./launchers/henubci.command workflow --steps '[{"action":"deadline","task_id":7,"deadline":"2027-01-04T18:00:00+08:00"},{"action":"work_create","record":{"title":"模拟计划","description":"核对交付时间","status":"active"}}]'
```

## 组合操作约束

| action | 所需字段 |
| --- | --- |
| create | title、description、member_ids、group_ids。指定任务可附 assignments、deadline、delivery |
| assign | task_id、member_ids、group_ids。完整替换名单，可传 assignments 数组，每项为 member_id 和 description |
| deadline | task_id、deadline。时间必须带时区，null 清除期限 |
| review | task_id、submission_id、decision 和 reason。决定为 approve 或 return，退回必填原因 |
| work_create | record |
| course_create | course |
| notifications_read | ids |

同一任务、消息或附件不能重复操作，不能嵌套或引用前一步新生成的编号。组合草稿不支持删除、上传或代为提交成果。需要先布置再提交、验收时，按每一步的回执和权限分别推进。确认前站点重查所有步骤，任一步失败整组回滚。成功后按原顺序查看 result.results。通知产生的外部投递不属于本地验收。

超时后先查原操作，同一份草稿重试可复用 `request_id` 或 `--request-id` 的 UUID。内容有变需重新核对。

## 小组、附件与整表操作

下列 7 个入口只在任务模式注册。先确认连接指向预期的站点。下方参数均为模拟数据。任务综合编辑、组员调整和整表导入均单独核对，不能放入组合操作。

| AI 工具 | 终端入口 | 确认前检查 |
| --- | --- | --- |
| `list_project_groups` | `groups` | 可见小组、成员内部编号和本人管理权限，省略学号 |
| `prepare_group_change` | `group --change JSON` | 创建、改名、增加或移除成员、转让、解散。已有小组只允许当前组长操作，检查受影响的进行中任务 |
| `prepare_replace_task` | `replace ID --task JSON` | 发布人完整替换任务，核对移除的附件、成员和分工。已有提交时变更类型或交付方式可能开启新轮次 |
| `list_unbound_attachments` | `files --offset 0` | 本人未关联附件，每页最多 50 份。hasMore 为真时加 50，清理后从首页刷新 |
| `request_attachment_cleanup` | `cleanup-file UUID` | 逐份核对文件名、大小和编号。本人确认后永久删除，以 deleted 为准。已绑定任务历史的文件受保护 |
| `prepare_schedule_import` | `import-schedule --courses JSON` | 覆盖本人当前学期课表，1 至 200 门。确认后创建版本，原表中未列出的课程会移除 |
| `request_henu_sync` | `henu-sync` | 本人只在独立终端授权拉取并输入教务密码。凭据交当前网站处理。返回错误行、空表或行数不符时停止 |

```bash
./launchers/henubci.command groups
./launchers/henubci.command group --change '{"operation":"add","group_id":3,"student_id":7}'
./launchers/henubci.command files --offset 0
./launchers/henubci.command import-schedule --courses '[{"semester_id":1,"name":"示例课","weekday":2,"start_period":1,"end_period":2,"weeks":[1,2]}]'
./launchers/henubci.command replace 8 --task '{"title":"示例","description":"模拟内容","kind":"assigned","delivery":"individual","deadline":null,"capacity":null,"member_ids":[7],"group_ids":[],"file_ids":[],"assignments":[]}'
```

小组操作的 operation 取 create、rename、add、remove、transfer 或 delete。除创建外都传 group_id。创建和改名传 name，人员操作传 student_id。综合编辑传完整内容，空数组会清空对应项。保留的旧要求附件也应列入 file_ids。

教务同步从已登录网站获取本人课程，用同一整表导入路径创建待确认草稿。网站按文本导入记录该版本。模型只能获得课程预览，禁止向聊天发送学号、密码或配对码。拉取成功后仍需核对当前学期、节次、新旧课表和要移除的课程。遇到超长表单时，在独立终端运行 `./launchers/henubci.command decide 操作编号` 查看完整内容。未取得回执时先查询原编号。

组合操作保证同一数据库事务内的写入和回执一起成功或回滚。独立上传、清理文件及外部消息投递不属于组合事务。已成功的操作没有通用的一键撤销。
