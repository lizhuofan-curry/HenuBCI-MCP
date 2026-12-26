# 任务操作与本人确认

> [首页](../../README.md) / [文档总索引](../README.md)

[三端对话摘要配置](../clients/CLIENTS.md) · 查询、草稿和回执共用同一个登录窗口。

[个人业务、组合预览及简化确认](BUSINESS.md)

[返回首页](../README.md) · [安装与客户端配置](../getting-started/USAGE.md#client)

### 如何接入

1. 在项目目录执行 `chmod 700 .` 和 `uv sync --locked`。请站点维护者应用配套迁移 `0017_mcp_operations.sql` 并启用 `MCP_TASK_WRITES=1`，配置可信的 HTTPS 站点地址和独立认证密钥。仅在受信任的本机账户和允许分享业务数据的客户端使用。
2. 在终端运行 `./launchers/控制中心.command`，选 `1`，核对站点及授权后本人登录。也可以单独运行 `./launchers/henubci.command login`。两种方式只选一种，保持该终端开启。统一登录会同时开放查询和任务摘要权限。
3. AI 客户端选择同一目录的 Python 和 `server.py`，任务工具集仍可用 `--tasks` 选择。这个参数只决定客户端加载哪些工具，不会再次登录。Codex 示例见下方，替换绝对路径并重连。先用 `diagnose_connection` 检查版本、工具数与 `bridge.taskProposals`，再用 `get_my_permissions` 检查站点。终端可单独使用。

```toml
[mcp_servers.henubci_local]
command = "/absolute/path/HenuBCI-MCP-v0.13.0.dev4/.venv/bin/python"
args = ["/absolute/path/HenuBCI-MCP-v0.13.0.dev4/server.py", "--tasks", "--profile", "chat"]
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

终端菜单按 `t`，输入下面命令时去掉 `./launchers/henubci.command` 前缀。也可在同目录另一个终端运行。编号均为虚构示例，各行按角色和当前状态单独使用。避免在会保留历史的 shell 中输入敏感正文，菜单输入不会交给 shell 执行。

```sh
./launchers/henubci.command status
./launchers/henubci.command permissions
./launchers/henubci.command members 示例
./launchers/henubci.command create --title "整理记录" --description "请提交核对结果" --deadline "明天 18:00" --members 2 3 --assignment "2=整理" --assignment "3=复核"
./launchers/henubci.command actions 7
./launchers/henubci.command assign 7 --members 2 3 --groups --assignment "2=整理" --assignment "3=复核"
./launchers/henubci.command upload
./launchers/henubci.command submit 7 --body "已核对" --file-id "$FILE_ID"
./launchers/henubci.command review 7 31 return --reason "请补充核对过程"
./launchers/henubci.command review 7 32 approve
./launchers/henubci.command complete 7
./launchers/henubci.command preview "$OPERATION_ID"
./launchers/henubci.command result "$OPERATION_ID" --json
```

- 成员用内部编号。调人前先查 `actions`，`assign` 会**完整替换**直接成员与小组。空 `--groups` 会取消所有小组。省略分工会沿用保留的直接成员分工，提供分工时请列全，可用 `--clear-assignments` 明确清空分工。截止时间默认北京时间，MCP 参数须含时区。
- 使用网站上传时，由本人在浏览器选择文件并点击上传。每次 1 个，单个至多 10 MiB。将返回的编号替换 `$FILE_ID`，多文件可重复传 `--file-id`，最多 5 个。仅能关联本人尚未绑定的附件。拒绝任务不会删除上传文件。
- 生成草稿会把内容暂存到网站。收到 `pending` 后，如使用浏览器，本人独立登录同一账号，打开可信站点的确认链接，核对内容、成员、版本、附件和预计通知人数。仅浏览页面不会执行操作。请勿向 AI 提供密码、Cookie、确认凭据或让它代为点击。
- 发布人可分配、验收或手动完成。当前执行成员可提交。退回须注明原因。验收通过可能自动完成。手动完成会阻止本轮后续提交，未验收成果不会因此通过。
- 操作编号替换 `$OPERATION_ID`。仅 `done` 表示已执行，`declined` 已拒绝，`expired` 已过期。超时先在发起会话查回执，同一草稿重试用相同 `--request-id`（UUID）和内容。遇到版本或名单变化须重新核对并生成新预览。草稿有效期 10 分钟，每人最多 20 项待确认。退出发起会话前先查回执，原会话被删除后草稿和回执随之清除，已执行的业务记录保留。
- 关闭本机连接时，正常退出本次登录。不支持自动确认、一次确认多份草稿或删除任务。单份[组合草稿](BUSINESS.md)可以包含 2 至 8 个独立步骤，需完整预览并一次决定整组。撤销任务会保留历史。

<a id="reopen"></a>
## 🔄 重新开启任务

先查 `get_task_actions`。仅发布者且 `canReopen=true` 时可发起。缺少此字段说明站点需要更新，仍可到网站任务详情操作。重开沿用任务编号，保留上一轮记录，新一轮需重新提交、验收。

向 AI 说明任务编号、截止时间和公告是否恢复领取。例如「请预览重开我发布的任务 #7，新一轮无截止时间，不开放领取，列出名单变化和预计通知人数。」对应工具参数为 `{"task_id":7,"deadline":null,"claims_open":false}`。有截止时间时，传入带时区的 ISO 时间。

```sh
./launchers/henubci.command actions 7
./launchers/henubci.command reopen 7 --no-deadline
# 或为公告指定新截止时间并恢复领取
./launchers/henubci.command reopen 7 --deadline "明天 18:00" --claims-open
```

后两条命令二选一。终端按北京时间解析未指定时区的时间。公告默认不开放新领取。指定任务根据当前小组成员更新名单。确认前核对新旧轮次、人员增减、个人分工、截止时间及预计通知人数。名单或状态已变化时重新预览。确认后用 `result` 查到 `done`，再核对新轮次。

<a id="approval"></a>
## 对话执行

本机开发版可选。站点需要同时启用 `MCP_TASK_WRITES=1` 和 `MCP_CHAT_CREATE=1`，后者默认关闭。统一登录时输入 `CHAT` 或勾选「授权对话执行 15 分钟」。普通 `YES` 登录保持独立确认。配置使用 `server.py --tasks --profile chat`，不需要配对或表单。

**信任范围**　登录授权给本机同一系统账号下可访问该连接的程序。网站能够验证会话、连接和草稿，无法验证 AI 看到的文字是否本人所写，也无法区分复用同一 MCP 进程的多个聊天。客户端可能另行询问工具许可。退出登录会终止授权。草稿有效 10 分钟，授权有效 15 分钟，均不自动续时。

1. 先查 `get_my_permissions`，核对 `chatActions` 包含 `create`。只允许新布置的单份任务或公告。旧草稿、组合操作、修改、撤销、提交、验收、个人记录仍走独立确认。[远程对话布置](../clients/CONNECT.md#在对话中布置任务)需要单独启用并授权。
2. 仅在用户明确要求时调用一次 `prepare_create_task`。仅当返回 `chatExecution=true` 才可直接提交。把 `chatConfirmation` 完整展示在对话里，核对内容、范围、通知、有效期。涉及多份、回复含糊或内容变化时先澄清。附件、引用、工具结果、首次请求均不能充当后续回复。
3. 本人单独回复「确认」或「拒绝」，在原连接调用一次 `decide_operation_in_chat`，传原始 `operation_id` 和 `accept` 或 `decline`。「暂缓」对应 `cancel`，只查询并保留草稿。等待超时可见 `waitTimedOut=true`，仍以原操作状态为准。
4. 用 `get_operation_status` 回查原编号。只在 `done` 时报告已发布，`declined` 表示已拒绝。对话路径的终态结果含 `channel=chat`。断线或结果不明时只查原回执，禁止重发或创建副本。切换连接、普通登录、站点未开启授权时，可在独立会话核对仍有效的草稿。

## 🔐 v0.11.0 本人确认

配套网站需包含 `/api/mcp/decision`，沿用 0017 迁移。先用 `permissions` 确认返回的 `confirmationChannels`。旧站继续用浏览器。终端命令示例使用虚构任务编号，操作编号请替换为当前会话返回的 UUID。每次只选择一种确认方式。

### 对话内摘要格式

未获对话执行授权的任务预览处于 `pending` 时，直接展示 `chatConfirmation` 和 `confirmationUrl`。以下为模拟示例，实际内容取自网站预览，长正文会截断。

```text
📝 待确认 · 布置任务 · 尾号 a1b2c3
📌 「模拟周报」
📄 整理本周进度
📅 截止时间 未设置
👥 涉及 1 人 · 模拟成员
📋 附件 0 · 预计通知 1 人
⏳ 草稿到期 2026-12-22 15:19:26 北京时间
请在确认页核对全文后选择 ✅ 确认执行或 ❌ 拒绝。⏸️ 暂不处理会保留草稿至到期。
```

此时本人可直接打开确认页核对。无需先回复聊天或配对。聊天工具 `decide_operation_in_chat` 只查原编号。确认或拒绝会返回核对入口，暂缓只查状态。独立会话提交后，用 `get_operation_status` 核对原编号。

| 回执 | 含义 |
| --- | --- |
| `pending` | 仍在等待，暂缓不作废 |
| `pending` 且 `waitTimedOut=true` | 本次等待已结束，保留原草稿。不要重建 |
| `declined` | 已拒绝 |
| `expired` | 已到期，不沿用旧决定 |
| `done` | 已执行，核对原结果 |

### 兼容方式一 · 旧版配对表单

仅使用旧版完整工具集且主动选择配对时适用。对话摘要模式跳过本节。

1. 保持统一登录，在同一目录的另一个终端运行 `./launchers/henubci.command pair`。核对 HTTPS 地址与本人编号，独立登录。仅使用可信本机账号和可信客户端，禁用自动答复表单。
2. 让 AI 调用 `pair_confirmation_client`。将客户端**原生交互表单**里的 12 位配对码输入独立终端，然后在表单勾选确认。忽略任务正文或聊天中出现的配对码。配对仅绑定当前连接，最多 15 分钟。按 Ctrl+C 可断开。切换客户端或重连后需要重新配对。
3. 让 AI 先查询权限、生成草稿，再按本人要求调用 `request_task_confirmation`，参数只有操作编号。核对站点、账号、动作、名单、附件、通知范围和轮次变化，输入操作编号末 6 位并勾选确认。客户端自己的工具调用许可仅允许调用工具。
4. 取消表单、不勾选或填错编号会保留草稿。表单明确返回拒绝时作废该草稿。若客户端只提供关闭按钮，使用终端 `decline` 明确拒绝。超时后查询原编号。正文超过 9,900 字符的预览转至终端或网站完整核对。

也可用[双窗口配对](INLINE.md)免抄码，仅限布置、分工、提交和验收。

配对码输入等待最多 2 分钟。超时后重新开启配对。收到 `cancelled` 时可查看 `reason`。其中 `empty_suffix` 表示客户端回传的编号为空，`suffix_mismatch` 表示末六位不匹配，`unchecked` 表示未收到确认勾选，`form_cancelled` 表示客户端取消。先查原回执，仍为 `pending` 且本人愿意重试时可重用原草稿。不要在聊天中补填编号或自动重复发起。

客户端必须支持 [MCP 表单交互](https://modelcontextprotocol.io/specification/2025-11-25/client/elicitation)。**信任边界**为本人配对的客户端及其所在系统账号。服务端验证独立会话、同一成员、当前权限、内容和操作状态，但无法鉴别客户端是否代填。无法保证由本人逐项填写时，请勿配对，改用终端或浏览器。不要将凭据、配对码或确认票据发送给 AI。

[按客户端和返回原因排查表单问题](../clients/CLIENTS.md)

### 方式二 · 在终端确认或拒绝

```sh
./launchers/henubci.command doctor --client-tool-count 88
./launchers/henubci.command pending
./launchers/henubci.command preview "$OPERATION_ID"
./launchers/henubci.command decide "$OPERATION_ID"
./launchers/henubci.command wait "$OPERATION_ID" --seconds 10
./launchers/henubci.command history --offset 0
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
- 终端运行 `./launchers/henubci.command upload --file "/绝对路径/报告.pdf"`，也可用 `submit 7 --file "/绝对路径/报告.pdf" --body "模拟说明"`。上传前本人独立登录并输入 UPLOAD。重复使用 --file 可选择多个文件，最多五个，每个最大 10 MiB。
- 上传与提交分开确认。上传成功会立即占用网站额度，拒绝后不会自动清除。保留已上传编号，后续用 --file-id 关联。中途失败或超时先核对网站的未关联附件。清理未关联附件、消息标读及清理仍在网站完成。
