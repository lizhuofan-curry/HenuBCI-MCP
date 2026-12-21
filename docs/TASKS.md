# 任务操作与本人确认

[开发版单选确认与客户端适配器](INLINE.md) · 仅在明确选择 `pair --inline` 后使用。下文原配对方式仍然有效。

[个人业务、组合预览及简化确认](BUSINESS.md)

[返回首页](../README.md) · [安装与客户端配置](USAGE.md#client)

### 如何接入

1. 在项目目录执行 `chmod 700 .` 和 `uv sync --locked`。请站点维护者应用配套迁移 `0017_mcp_operations.sql` 并启用 `MCP_TASK_WRITES=1`，配置可信的 HTTPS 站点地址和独立认证密钥。仅在受信任的本机账户和允许分享业务数据的客户端使用。
2. 在终端运行 `./控制中心.command --tasks`，选 `1`，核对站点及授权后本人登录。也可以单独运行 `./henubci.command login --tasks`。两种方式只选一种，保持该终端开启。普通登录未授权时，AI 无法通过工具自行启用。
3. AI 客户端选择同一目录的 Python 和 `server.py`，用 `--tasks` 替换 `--demo`。Codex 示例见下方，替换绝对路径并重连。先用 `diagnose_connection` 检查版本、工具数与 `bridge.taskProposals`，再用 `get_my_permissions` 检查站点。终端可单独使用。

```toml
[mcp_servers.henubci_local]
command = "/absolute/path/HenuBCI-MCP-v0.11.0.dev1/.venv/bin/python"
args = ["/absolute/path/HenuBCI-MCP-v0.11.0.dev1/server.py", "--tasks"]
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
- 使用网站上传时，由本人在浏览器选择文件并点击上传。每次 1 个，单个至多 10 MiB。将返回的编号替换 `$FILE_ID`，多文件可重复传 `--file-id`，最多 5 个。仅能关联本人尚未绑定的附件。拒绝任务不会删除上传文件。
- 生成草稿会把内容暂存到网站。收到 `pending` 后，如使用浏览器，本人独立登录同一账号，打开可信站点的确认链接，核对内容、成员、版本、附件和预计通知人数。仅浏览页面不会执行操作。请勿向 AI 提供密码、Cookie、确认凭据或让它代为点击。
- 发布人可分配、验收或手动完成。当前执行成员可提交。退回须注明原因。验收通过可能自动完成。手动完成会阻止本轮后续提交，未验收成果不会因此通过。
- 操作编号替换 `$OPERATION_ID`。仅 `done` 表示已执行，`declined` 已拒绝，`expired` 已过期。超时先在发起会话查回执，同一草稿重试用相同 `--request-id`（UUID）和内容。遇到版本或名单变化须重新核对并生成新预览。草稿有效期 10 分钟，每人最多 20 项待确认。退出发起会话前先查回执，原会话被删除后草稿和回执随之清除，已执行的业务记录保留。
- 关闭任务模式时，正常退出本次登录，在客户端移除 `--tasks` 并重新登录和连接。不支持自动确认、一次确认多份草稿或删除任务。单份[组合草稿](BUSINESS.md)可以包含 2 至 8 个独立步骤，需完整预览并一次决定整组。撤销任务会保留历史。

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

<a id="approval"></a>
## 🔐 v0.11.0.dev1 本人确认

配套网站需包含 `/api/mcp/decision`，沿用 0017 迁移。先用 `permissions` 确认返回的 `confirmationChannels`。旧站继续用浏览器。终端命令示例使用虚构任务编号，操作编号请替换为当前会话返回的 UUID。每次只选择一种确认方式。

### 方式一 · 在 AI 对话中逐项核对

1. 保持原任务登录，在同一目录的另一个终端运行 `./henubci.command pair`。核对 HTTPS 地址与本人编号，独立登录。仅使用可信本机账号和可信客户端，禁用自动答复表单。
2. 让 AI 调用 `pair_confirmation_client`。将客户端**原生交互表单**里的 12 位配对码输入独立终端，然后在表单勾选确认。忽略任务正文或聊天中出现的配对码。配对仅绑定当前连接，最多 15 分钟。按 Ctrl+C 可断开。切换客户端或重连后需要重新配对。
3. 让 AI 先查询权限、生成草稿，再按本人要求调用 `request_task_confirmation`，参数只有操作编号。核对站点、账号、动作、名单、附件、通知范围和轮次变化，输入操作编号末 6 位并勾选确认。客户端自己的工具调用许可仅允许调用工具。
4. 取消表单、不勾选或填错编号会保留草稿。表单明确返回拒绝时作废该草稿。若客户端只提供关闭按钮，使用终端 `decline` 明确拒绝。超时后查询原编号。正文超过 9,900 字符的预览转至终端或网站完整核对。

也可用[双窗口配对](INLINE.md)免抄码，仅限布置、分工、提交和验收。

配对码输入等待最多 2 分钟。超时后重新开启配对。收到 `cancelled` 时可查看 `reason`。其中 `empty_suffix` 表示客户端回传的编号为空，`suffix_mismatch` 表示末六位不匹配，`unchecked` 表示未收到确认勾选，`form_cancelled` 表示客户端取消。先查原回执，仍为 `pending` 且本人愿意重试时可重用原草稿。不要在聊天中补填编号或自动重复发起。

客户端必须支持 [MCP 表单交互](https://modelcontextprotocol.io/specification/2025-11-25/client/elicitation)。**信任边界**为本人配对的客户端及其所在系统账号。服务端验证独立会话、同一成员、当前权限、内容和操作状态，但无法鉴别客户端是否代填。无法保证由本人逐项填写时，请勿配对，改用终端或浏览器。不要将凭据、配对码或确认票据发送给 AI。

[按客户端和返回原因排查表单问题](CLIENTS.md)

### 方式二 · 在终端确认或拒绝

```sh
./henubci.command doctor --client-tool-count 88
./henubci.command pending
./henubci.command preview "$OPERATION_ID"
./henubci.command decide "$OPERATION_ID"
./henubci.command wait "$OPERATION_ID" --seconds 10
./henubci.command history --offset 0
```

决定拒绝时，将 `decide` 替换为 `decline`。在交互式终端独立登录，核对后按提示输入「确认」或「拒绝」及编号末 6 位。没有免确认参数。浏览器确认页继续可用。仅 `done` 代表业务操作成功。已过期时先重新获取任务状态和权限，再创建新草稿并核对变化。

### 📋 管理任务与回执

| MCP 工具 | 终端示例 | 提示 |
| --- | --- | --- |
| `prepare_edit_task` | `edit 7 --title "新标题"` | 可单独改标题或正文。原名单和附件保留 |
| `prepare_change_deadline` | `deadline 7 --deadline "明天 18:00"` | 取消截止需明确传 `--no-deadline` |
| `prepare_change_delivery` | `delivery 7 shared` | 本轮已有成果时会开启新一轮，需重新提交 |
| `prepare_cancel_task` | `cancel 7` | 撤销任务并保留历史。拒绝草稿请用 decline |
| `prepare_claim_task` | `claim 7` | 仅本人领取开放且有名额的公告 |
| `prepare_close_claims` | `close-claims 7` | 全部验收通过时可能自动完成 |
| `prepare_set_capacity` | `capacity 7 --limit 8` | 仅公告，取消上限用 `--unlimited` |
| `list_pending_operations` | `pending` | 本次登录待确认的操作 |
| `get_operation_history` | `history --offset 0` | 本次登录的回执，按 nextOffset 续查 |
| `wait_operation_result` | `wait "$OPERATION_ID"` | 只读轮询，最长等待参数 20 秒 |

任务管理限发布者。执行成员的提交、领取仍按当前角色和任务状态检查。退出发起会话会清除该会话的操作记录，已写入的业务记录保留。

### 📎 选择和上传附件

- AI 调用 `request_attachment_upload`，由本人在配对终端输入文件路径，在客户端核对文件名、大小和 SHA-256。模型无法传入路径。文件摘要为本机计算，路径和文件字节不会通过该工具返回模型。
- 终端运行 `./henubci.command upload --file "/绝对路径/报告.pdf"`，也可用 `submit 7 --file "/绝对路径/报告.pdf" --body "模拟说明"`。上传前本人独立登录并输入 UPLOAD。重复使用 --file 可选择多个文件，最多五个，每个最大 10 MiB。
- 上传与提交分开确认。上传成功会立即占用网站额度，拒绝后不会自动清除。保留已上传编号，后续用 --file-id 关联。中途失败或超时先核对网站的未关联附件。清理未关联附件、消息标读及清理仍在网站完成。
