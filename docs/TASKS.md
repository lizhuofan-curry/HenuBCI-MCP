# 任务操作与本人确认

[返回首页](../README.md) · [安装与客户端配置](USAGE.md#client)

### 如何接入

1. 在项目目录执行 `chmod 700 .` 和 `uv sync --locked`。请站点维护者应用配套迁移 `0017_mcp_operations.sql` 并启用 `MCP_TASK_WRITES=1`，配置可信的 HTTPS 站点地址和独立认证密钥。仅在受信任的本机账户和允许分享业务数据的客户端使用。
2. 在终端运行 `./控制中心.command --tasks`，选 `1`，核对站点及授权后本人登录。也可以单独运行 `./henubci.command login --tasks`。两种方式只选一种，保持该终端开启。普通登录未授权时，AI 无法通过工具自行启用。
3. AI 客户端选择同一目录的 Python 和 `server.py`，用 `--tasks` 替换 `--demo`。Codex 示例见下方，替换绝对路径并重连。先用 `diagnose_connection` 检查版本、工具数与 `bridge.taskProposals`，再用 `get_my_permissions` 检查站点。终端可单独使用。

```toml
[mcp_servers.henubci_local]
command = "/absolute/path/HenuBCI-MCP-v0.8.0/.venv/bin/python"
args = ["/absolute/path/HenuBCI-MCP-v0.8.0/server.py", "--tasks"]
```

### 从草稿到回执

可以对 AI 说「检查我能否布置任务。让选定的两位成员分别整理记录和复核，明天 18 点前提交。只生成预览，列出姓名、编号、分工和通知范围，给我确认链接。」

| 用途 | MCP 工具 | 终端命令 |
| --- | --- | --- |
| 本人权限、单项权限和待验收成果编号 | `get_my_permissions`、`get_task_actions` | `permissions`、`actions` |
| 布置指定任务或公告 | `prepare_create_task` | `create` |
| 调整人员、小组及分工 | `prepare_assign_task` | `assign` |
| 打开手动上传入口 | `prepare_attachment_upload` | `upload` |
| 提交或重交成果 | `prepare_submit_result` | `submit` |
| 通过或退回最新版 | `prepare_review_result` | `review` |
| 手动结束当前轮 | `prepare_complete_task` | `complete` |
| 重开已完成或已撤销的任务 | `prepare_reopen_task` | `reopen` |
| 核对预览、查询回执 | `get_operation_preview`、`get_operation_status` | `preview`、`result` |

终端菜单按 `t`，输入下面命令时去掉 `./henubci.command` 前缀。也可在同目录另一个终端运行。编号均为虚构示例，各行按角色和当前状态单独使用。避免在会保留历史的 shell 中输入敏感正文，菜单输入不会交给 shell 执行。

```sh
./henubci.command status
./henubci.command permissions
./henubci.command members 示例
./henubci.command create --title "整理记录" --description "请提交核对结果" --deadline "明天 18:00" --members 2 3 --assignment "2=整理" --assignment "3=复核"
./henubci.command actions 7
./henubci.command assign 7 --members 2 3 --groups --assignment "2=整理" --assignment "3=复核"
./henubci.command upload
./henubci.command submit 7 --body "已核对" --file-id "$FILE_ID"
./henubci.command review 7 31 return --reason "请补充核对过程"
./henubci.command review 7 32 approve
./henubci.command complete 7
./henubci.command preview "$OPERATION_ID"
./henubci.command result "$OPERATION_ID" --json
```

- 成员用内部编号。调人前先查 `actions`，`assign` 会**完整替换**直接成员与小组。空 `--groups` 会取消所有小组。省略分工会沿用保留的直接成员分工，提供分工时请列全，可用 `--clear-assignments` 明确清空分工。截止时间默认北京时间，MCP 参数须含时区。
- 上传由本人在浏览器选文件并点击上传。每次 1 个，单个至多 10 MiB。将返回的编号替换 `$FILE_ID`，多文件可重复传 `--file-id`，最多 5 个。仅能关联本人尚未绑定的附件。拒绝任务不会删除上传文件。
- 生成草稿会把内容暂存到网站。收到 `pending` 后，本人用浏览器独立登录同一账号，打开可信站点的确认链接，核对内容、成员、版本、附件和预计通知人数。仅浏览页面不会执行操作。请勿向 AI 提供密码、Cookie、确认凭据或让它代为点击。
- 发布人可分配、验收或手动完成。当前执行成员可提交。退回须注明原因。验收通过可能自动完成。手动完成会阻止本轮后续提交，未验收成果不会因此通过。
- 操作编号替换 `$OPERATION_ID`。仅 `done` 表示已执行，`declined` 已拒绝，`expired` 已过期。超时先在发起会话查回执，同一草稿重试用相同 `--request-id`（UUID）和内容。遇到版本或名单变化须重新核对并生成新预览。草稿有效期 10 分钟，每人最多 20 项待确认。退出发起会话前先查回执，原会话被删除后草稿和回执随之清除，已执行的业务记录保留。
- 关闭任务模式时，正常退出本次登录，在客户端移除 `--tasks` 并重新登录和连接。没有自动执行、批量确认、删除或撤销任务的 MCP 工具。

<a id="reopen"></a>
## 🔄 重新开启任务

先查 `get_task_actions`。仅发布者且 `canReopen=true` 时可发起。缺少此字段说明站点需要更新，仍可到网站任务详情操作。重开沿用任务编号，保留上一轮记录，新一轮需重新提交、验收。

向 AI 说明任务编号、截止时间和公告是否恢复领取。例如「请预览重开我发布的任务 #7，新一轮无截止时间，不开放领取，列出名单变化和预计通知人数。」对应工具参数为 `{"task_id":7,"deadline":null,"claims_open":false}`。有截止时间时，传入带时区的 ISO 时间。

```sh
./henubci.command actions 7
./henubci.command reopen 7 --no-deadline
# 或为公告指定新截止时间并恢复领取
./henubci.command reopen 7 --deadline "明天 18:00" --claims-open
```

后两条命令二选一。终端按北京时间解析未指定时区的时间。公告默认不开放新领取。指定任务根据当前小组成员更新名单。确认前核对新旧轮次、人员增减、个人分工、截止时间及预计通知人数。名单或状态已变化时重新预览。确认后用 `result` 查到 `done`，再核对新轮次。

### 网站与任务工具的覆盖范围

- 已支持布置、分工、提交与重交、通过与退回、手动完成、重开和回执查询。所有任务写操作都先预览，AI 和终端不能代为确认。
- 编辑任务要求、修改进行中任务的截止时间或交付方式、撤销、领取公告、停止领取和设置人数上限，请在网站操作。
- 附件由本人在网站选取上传或清理。站内消息支持查询，标记已读和清理已读消息请在网站操作。
