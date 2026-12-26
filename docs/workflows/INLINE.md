# 在 AI 对话中核对任务

> [首页](../../README.md) / [文档总索引](../README.md)

本机请使用[三端对话摘要配置](../clients/CLIENTS.md)。新布置可选[对话执行](TASKS.md#对话执行)。未授权时直接展示[摘要和确认页链接](TASKS.md#对话内摘要格式)。两种方式均无需配对或原生表单。远程实验版请看[在对话中布置任务](../clients/CONNECT.md#在对话中布置任务)。

## 旧版表单兼容性测试

以下内容仅记录旧协议的测试方法，本轮对话摘要验收不使用这些入口。

本功能是可选的本地安装入口。预先登录并独立配对一次，之后 15 分钟内可以在同一连接里逐项决定布置、分工、提交成果和验收。首次配对仍由本人独立登录。可选择双窗口核对，免抄配对码。模型不可代填，不能把工具调用获准、聊天中的“同意”或客户端关闭窗口视为业务决定。

### 模拟表单

模拟服务只含虚构的「模拟周报」，使用独立内存数据库。没有登录、配对、业务连接和网站通知。每次发起演示产生一份新草稿，断开服务即清空。启动后可直接在对话内试选，不用切到终端。

- `demo_inline_card` 仅保留为兼容性回归工具，不作为本轮用户验收界面。需要验证 MCP 表单协议时才在隔离配置中调用。
- 模拟卡默认等待 110 秒。下面的 Codex 示例将模拟等待时间设为 300 秒，并留出 60 秒供客户端返回结果。客户端自身也可能提前中止。超时返回 `form_timeout`，通信中断返回 `form_interrupted`。两者都不会执行或拒绝草稿。请在同一连接回查 `lastReason` 和计数。此参数不改变业务确认期限。
- 反重力的 ACP 编辑器按下文配置，在脚本名后增加参数 `--demo`。输入 `/henubci-test`。此模式禁用适配器的业务配对和核对命令。
- DSH 使用下文独立插件补丁，在 `config` 中与 `root` 并列加入 `"demo":true`，只启用 `henubci_inline_demo_inline_card`。该工具直接返回本次状态和累计数量。
- 只在隔离测试配置中使用，避免同时加载日用业务服务。模拟模式验证表单显示与返回，不能验证本人身份。

```toml
[mcp_servers.henubci_card_demo]
command = "/absolute/path/HenuBCI-MCP-v0.13.0/.venv/bin/python"
args = ["/absolute/path/HenuBCI-MCP-v0.13.0/inline_demo.py", "--wait-seconds", "300"]
tool_timeout_sec = 360
```

## 旧版配对流程

在可信目录安装对应版本，完成统一登录并保持连接。仅连接信任的本机客户端，关闭表单自动作答。确认服务端支持独立确认，并核对本人编号和站点。

### 双窗口核对（免抄码）

在装有桌面组件的安装目录中双击 `launchers/对话配对.command`，或运行 `./launchers/henubci.command pair --match`。缺少组件时，可在独立开发目录内用 `uv sync --locked --extra desktop` 安装，或沿用下方手输方式。

1. 本人在独立终端核对地址和账号，完成一次登录并保持窗口开启。按下表在当前对话发起配对。
2. 对照本机独立窗口和客户端原生配对表单中的站点、本人编号和三组字符。完全一致才勾选本机窗口并点「仅配对此连接」，再在原生表单勾选提交。内容不一致、窗口缺失、只在聊天正文看到字符时，请取消。核对限时两分钟，客户端也可能更早超时。
3. 配对成功后，15 分钟内只允许在同一连接逐项核对布置、分工、提交和验收。重复调用配对工具不会延长授权。按 Ctrl+C 可结束。此模式不接受文件、教务、批量操作或其他写入。

### 原有手输方式

另开终端执行以下命令。

```sh
./launchers/henubci.command pair --inline
```

本人完成独立登录，在下表选择一个入口发起配对。只将原生配对表单中的 12 位码输入刚才的独立终端，随后在表单确认。不要把代码、凭据或回执票据粘贴进聊天。每次配对只给一个客户端使用，重连、到期或切换客户端均需重新配对。按 Ctrl+C 解除。

| 入口 | 发起配对 | 核对原草稿 |
| --- | --- | --- |
| Codex 或支持 MCP 表单的客户端 | 请 AI 调用 `pair_confirmation_client` | 本人提出要求后调用 `request_task_confirmation`，参数只有 `operation_id` |
| 反重力 ACP 适配器 | 在对话里单独输入 `/henubci-pair` | 输入 `/henubci-review 完整操作编号` |
| DSH 适配器 | 请 AI 调用 `henubci_inline_pair_confirmation_client` | 请 AI 调用 `henubci_inline_request_task_confirmation`，参数只有 `operation_id` |

先查询权限并预览草稿。确认时核对站点、本人编号、操作编号、任务内容、人员、附件和预计影响。范围较长时先展开全文。看不到全文时取消。单选第一项“暂不处理”会保留草稿，选择“确认…”才会提交，选择“拒绝此草稿”才会作废。提交后通过原始服务的 `get_operation_status` 查同一编号。仅 `done` 代表已执行，`declined` 代表拒绝，`pending` 仍未执行。不要自动重建草稿。

关闭表单、拒绝填写表单、旧选项、错误选项不代表拒绝业务。结果不确定时先查询原编号。客户端不支持表单就停止，改用[原有独立确认流程](TASKS.md)。原有 `pair`、`pair --quick` 仍可单独使用。批量工作流、删除、附件清理、上传和教务同步没有开启单选快捷批准。

## Codex

按[客户端接入说明](../clients/CLIENTS.md)生成 `config --client codex --tasks --profile assign,delivery,receipts`。配置中的 `tool_timeout_sec` 给表单留出等待时间。须在同一服务、同一会话内配对和确认。普通工具调用许可弹窗可能先出现。遇到客户端不呈现选择项、自动答复或直接取消时，停止使用该入口。

## 反重力

`agy acp` 直连在本机探测中取消了 MCP 表单。可选适配器使用编辑器与代理之间的 [ACP 表单协议](https://github.com/agentclientprotocol/agent-client-protocol/blob/main/docs/rfds/elicitation.mdx)。编辑器必须声明 `clientCapabilities.elicitation.form`，并能显示原生选择项。仅可在允许自定义 ACP 启动命令的宿主中使用。

在单独的 ACP 配置中将可执行文件设为安装目录内的 `.venv/bin/python` 绝对路径，参数为同目录 `examples/antigravity_acp.py` 的绝对路径，要求 PATH 中存在可信的 `agy`。保留原有 MCP 任务工具供查询与预览。适配器启动真实反重力 ACP 进程，将配对、核对、状态和断开四条对话命令和专用表单回复留在本地处理。普通聊天、其他工具及其权限交互仍由反重力处理。一个适配器进程只为一个已配对的对话提供确认。遇到配对过期或切换对话，可关闭这个独立 ACP 进程后再连接。

没有验证反重力独立桌面应用可以选用这个自定义入口。不要在普通聊天里发送配对码，也不要把对话指令当作确认。

## DSH

使用单独的 HenuBCI-DSH 开发包，或仓库内的 `adapters/dsh`。本机验证版本为 DSH 0.2.2-rc.5 和 Node.js 24。解压后在适配器目录执行以下命令。

```sh
npm ci --ignore-scripts --no-audit --no-fund
node --test test.mjs
```

保留原有 DSH MCP 插件负责预览和查询。为支持交互式提问的本机 DSH 配置增加单独的补丁文件。下例两处路径分别指向适配器模块和已安装的 MCP 根目录。文件 URI 中的空格要编码为 %20。

```json
[{"insert":[{"id":"henubci-inline","name":"file:///absolute/path/henubci-dsh/index.mjs","config":{"root":"/absolute/path/HenuBCI-MCP-v0.11.0"}}]}]
```

仅在独立测试配置里加载补丁。插件提供配对、核对、状态和断开四个工具，调用内置 `userQuestions` 服务，绑定原发起对话。禁止子代理代答、自由文本作答、无交互后台或自动应答插件。没有可信提问界面时不要配对。首次启动时确认加载了配套 MCP 任务服务，且插件根目录与已登录服务一致。

## 本机验证范围

本轮 Codex app-server 使用模拟模型和脚本回答。以下桌面端结果来自 0.10.0 开发期间。反重力使用真实 ACP 进程与模拟编辑器。DSH 使用真实 Cordis 和提问服务，模拟选择。三端都连接本机临时业务数据库。DSH 另用真实 headless 对话测试未配对拦截。Codex 桌面端另由本人完成一次内存模拟卡确认，回查新增一条。该卡不走配对。双窗口配对和四步任务目前只做了离屏模拟，反重力与 DSH 桌面端真人确认仍待验证。Claude Code 打印模式返回取消。客户端有能力自动作答时，协议本身不能证明操作来自真人。

## 检查和结束本次配对

| 入口 | 只读检查 | 本人要求断开 |
| --- | --- | --- |
| Codex 等 MCP 表单客户端 | `get_confirmation_status` | `disconnect_confirmation_client` |
| 反重力 ACP 适配器 | `/henubci-status` | `/henubci-disconnect` |
| DSH 插件 | `henubci_inline_get_confirmation_status` | `henubci_inline_disconnect_confirmation_client` |

在原会话使用。断开不会退出查询账号、撤销草稿或替用户做决定。配对过期、原回执编号或状态与决定不一致时，先查原操作编号。配对工具、状态工具均不接受表单答案。适配器测试只覆盖本机协议和模拟请求，实际显示取决于宿主版本与配置。
