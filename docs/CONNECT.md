# AI 接入中心与跨平台客户端

## 推荐方式：远程 Streamable HTTP

HenuBCI 的目标接入方式是远程服务。用户只需在客户端添加网站提供的 MCP 地址，首次调用在浏览器完成 OAuth 授权，不需要安装 Python、uv、仓库或本地 MCP 进程。配置中只应出现 HTTPS 地址，不要粘贴密码、Cookie、授权码或令牌。

接入中心生成的远程配置如下。Codex 使用 `url`，反重力使用 `serverUrl`，DSH 使用 `transport: "streamable-http"`，VS Code 使用 `type: "http"`。客户端完成授权后，直接询问“今天有哪些课？”即可验证连接。

客户端必须支持 Streamable HTTP 的 OAuth。若 DSH 版本只接受固定请求头，仍可使用远程地址，但令牌要由客户端的密钥管理器注入，不能写进配置、URL 或聊天。没有 OAuth 或安全令牌存储能力的客户端暂不列入免安装验收。

远程服务只有在站点部署 `mobile.gateway:factory`、HTTPS 反向代理和 OAuth 路由后才可用。本仓库当前只完成本地开发和隔离验收，尚未发布到正式站点，因此不能把本地地址当作公共服务地址。

## 本地模式

本地 `stdio` 仍作为离线演示、无远程站点或需要本机文件处理时的备用方案。它要求安装独立 Python 环境。旧版控制中心、Unix 登录套接字及本机配对流程均可继续使用。

## 桌面接入

1. 登录网站，打开「AI 接入中心」，选择客户端并复制远程配置。
2. 将片段合并到客户端的 MCP 设置，保留其他服务。Cursor、VS Code 可直接点击添加链接。
3. 客户端首次连接时核对 HTTPS 站点和权限，在浏览器完成授权，再询问“今天有哪些课？”。
4. 若客户端不支持 Streamable HTTP，再使用下方本地模式。远程服务需支持资源发现、S256 和动态注册本机回调，或已预登记固定 HTTPS 回调。

## 远程业务草稿的对话摘要

选择业务查询和草稿权限，保持对话配对选项关闭。直接展示 `chatConfirmation` 和 `confirmationUrl`，本人核对全文后在独立网站会话选择确认或拒绝。暂缓时保留草稿。发起连接按原编号查回执。无需开启下方兼容通道。

## 旧版配对兼容通道（Mac 本地测试）

首次 OAuth 授权仍在浏览器进行。开始一轮核对时，本人在本机控制中心独立登录、配对一次。随后 15 分钟内可在当前对话逐份决定布置、分工、提交、验收。每次只处理一份。其他操作继续使用原有渠道。

### 首次设置

1. 安装相同版本的 wheel、桌面控制中心（含 desktop 依赖）和需要的适配器。只在本机可信、逐项显示表单且不会自动回答的客户端启用。AI 无须知道登录凭据、配对字符或票据。
2. 在测试站「AI 接入」选客户端，勾选「启用对话内本人确认」，复制配置到**独立测试配置**。业务命令会带上 `--remote` 和 `--card-channel 通道名`。每条并发连接需使用不同的通道名。通道名以小写字母开头，最长 24 位，可包含小写字母、数字、短横线和下划线。仅在选择「业务查询和草稿」后提供原草稿验证。未启用时保留原行为。
3. 在当前对话展示任务预览返回的 `chatConfirmation` 摘要。控制中心打开「对话配对」，核对真实站点和通道名，独立登录原账号。两分钟内在 AI 会话发起配对，在两处核对站点、本人编号和三组字符。看不到独立窗口或信息不一致时取消。不得将配对码发送到聊天中。
4. 本人在对话中核对摘要，再通过已配对客户端、独立终端或浏览器提交确认、拒绝或暂缓。普通聊天文字只用于表达选择，不能替代可信确认通道。使用原业务连接的 `get_operation_status` 回查原编号。只有 `done` 算成功，`declined` 为已拒绝。状态不明确时停止，不自动重试。
5. 完成后解除配对。配对最长 15 分钟，单份草稿按自己的有效期过期。业务授权可在网站另行撤销。

| 客户端 | 通道与接入 | 如何发起 |
|---|---|---|
|Codex|通道 `codex`。复制的 TOML 已含独立的 `henubci_cards` 服务，即 `henubci-mcp --cards codex`。|先查 `get_confirmation_status` 的 `formSupported`，再按本人要求调用 `pair_confirmation_client` 和 `request_task_confirmation`。后者仅传 `operation_id`。|
|DSH|通道 `dsh`。安装配套插件及依赖，在接入页填入 MCP 与插件目录后复制合并配置。已配置插件时可只复制业务项。|使用 `henubci_inline_pair_confirmation_client` 和 `henubci_inline_request_task_confirmation`，由 DSH 的用户提问界面展示。|
|反重力|通道 `agy`。复制业务配置后，需另在支持自定义 ACP 和表单的编辑器中用安装目录的 Python 启动 `antigravity_acp.py --cards agy`。|在同一对话单独输入 `/henubci-pair`，随后输入 `/henubci-review 完整操作编号`。Mac 独立桌面端 2.35.2 直连 MCP 时工具可用，任务单选与复选框实测均取消。允许调用工具不会提交决定。ACP 编辑器是另一种接入方式。|

DSH 远程配置关闭自动重连，避免取消授权或连接中断后重复开启浏览器。若通道已占用，请先检查原会话。不要删除其他会话的连接文件。

DSH 插件配置示例，路径请换成本机可信安装目录。插件目录按随包锁文件安装依赖。业务服务与确认插件应在同一客户端使用。对话摘要模式不要求显示卡片。

```json
[{"insert":[{"id":"henubci-inline","name":"file:///absolute/path/henubci-dsh/index.mjs","config":{"root":"/absolute/path/HenuBCI-MCP-v0.13.0.dev4","channel":"dsh"}}]}]
```

### 权限与适用范围

- 业务侧仍为 63 项远程工具。确认侧 4 项在本机独立进程，远程 HTTP 不提供执行工具。原连接仅经私有 Unix 套接字向独立核对进程提供本人权限、本次授权的预览和回执。独立进程向同一网站核实完整内容并处理本人的决定。模型不能通过工具参数传入答案。
- 主机必须可信。协议不能证明一个自动答题的客户端有真人在场。配对期间只保留一个可信会话，避免共享连接或在同一系统账号运行不受信任的程序。无表单、断线、过期或账号不一致时不要把聊天文本当作批准。重连后旧授权的草稿不会转入新连接。
- 开发版测试覆盖了 Codex app-server、DSH 的 Cordis 提问组件和模拟 ACP 编辑器。选择由隔离测试脚本生成。桌面真人显示与选择仍需逐客户端验证。

## 权限和确认

|本人选择|提供的工具|
|---|---|
|仅查询 `personal:read`|`get_today_courses`、`get_my_task_summary`|
|另允许草稿 `tasks:prepare`|另加 `find_executor`、`prepare_task`、`get_task_receipt`|
|业务查询 · 基础查询加 `workspace:read`|32 项。含可见任务及成果、小组、附件清单、课表、空闲、个人工作记录、消息和报告|
|业务查询和草稿 · 以上全部权限加 `workspace:prepare`|63 项。含 25 个扩展预览工具、本人选附件入口、预览复查与回执|

客户端只能从本次请求的授权范围内选择。旧的 2 项和 5 项授权不会自动扩大。只读工具按网站当前可见范围返回。工具清单位于 [remote_catalog.py](../henubci_mcp/remote_catalog.py)。附件上传入口仅返回本人操作地址。远程不读电脑文件、OCR 缓存、关注历史、配对码或跨客户端操作列表，不提供确认执行接口。

- 可问「列出我的本周课表，帮我找一个共同空闲时段」「汇总本周已提交成果和实际验收记录」。
- 先用 `get_task_actions` 核实当前轮、权限与成员，再用 `prepare_assign_task` 预览完整分工，或通过 `prepare_submit_result` 和 `prepare_review_result` 分步处理。每一步确认后查 `get_operation_status`。重开已结束的任务使用 `prepare_reopen_task`。
- 组合预览 `prepare_workflow` 支持 2 到 8 个独立步骤。本人核对整组内容后选择确认或拒绝。回执为 `pending` 时尚未执行，`declined` 或 `expired` 时未执行。若为 `unverified`，请优先按编号核实。相同参数在当前扩展授权中复用编号。请勿为绕过已拒绝的决定重新发起操作。
- 启用预览须站点启用 `MCP_TASK_WRITES`。新站点的普通工作台查询可独立运行。客户端的工具枚举进程和聊天进程若分开启动，可能分别请求授权。仅信任本人发起的连接。联测可直接在目标会话内查询，避免额外启动探测进程。

可问「今天有哪些课？」「未来 24 小时有什么任务？」「给指定成员生成一份任务预览，先不要发布」。重名时停止。拒绝连接不会产生授权码。生成草稿后，用户先在对话中核对摘要，再通过已配对确认通道或另一浏览器会话独立登录同一账号检查预览，签发草稿的会话、其他成员和 AI 都不能代为确认。仅 `done` 算成功。同一授权内的重复草稿复用请求编号。重连后请先核实原预览，避免重复布置。

浏览器在 `/connect/oauth/manage` 可按客户端或全部撤销。注销、撤销或服务重启会中止后续访问，已有预览仍按网站规则过期。桌面桥接仅在进程内保存授权，重启需重新授权。临时回调只监听 127.0.0.1 的随机端口，等待最多 180 秒。

## 站点集成边界

- 新服务独立运行 `mobile.gateway:factory`，单进程，默认未接入站点。反向代理仅将 `/connect/mcp`、`/connect/oauth/*`、`/.well-known/oauth-protected-resource/connect/mcp` 和 `/.well-known/oauth-authorization-server/connect/oauth` 交给此服务，保留 Host。不要替换已有的根发现文档和 Claude 路由。
- 设置 `PUBLIC_HOST` 为该 HTTPS 站点的主机名。站点内部上游固定为 `http://app:3000`。仅在代理就绪后为网站设置 `MCP_CONNECT_ENABLED=1` 和同一站点的 `BETTER_AUTH_URL`。代理需限制请求体、注册频率、并发和超时，关闭含查询参数、请求体、Cookie 和授权头的日志。
- 运营者可通过 `HENUBCI_PUBLIC_CLIENTS` 预登记公开客户端，如 `{"lab-app":"https://client.example.org/callback"}`。本机动态注册仅接受一个显式非特权端口的回环 HTTP 回调；不根据客户端自报名称识别身份。授权最长 8 小时，访问令牌最长 10 分钟。刷新轮换，重复使用旧刷新令牌会使对应授权失效。授权表及站点会话仅保存在网关内存中。多实例需要另做共享存储和原子轮换。
- 开发版不接入市场发布。`python scripts/release/registry_preview.py <wheel 路径>` 只生成含 PyPI 和远程地址的本地元数据草案。待正式域名、发布权限和各平台验收完成后再审核登记。关闭网站功能开关并移除新路由、停止独立服务即可停用，未修改数据库结构。

## 复测

运行 `python -m unittest mobile.test_gateway mobile.test_claude mobile.test_app` 检查两套 OAuth 服务和旧版网页。全新环境安装 wheel 后运行 `python -I scripts/release/smoke_wheel.py`，核对默认模式和明确演示模式。只使用模拟成员。客户端配置检查、协议检查与客户端真人实测分别记录。

<a id="clients"></a>
## 三步接入图

开发版尚未上线。远程模式不要求本机安装 wheel，配置均来自已登录网站的「AI 接入中心」。已有配置请合并，保留其他服务。

| 客户端 | ① 选择入口 | → ② 添加服务 | → ③ 验证 |
| --- | --- | --- | --- |
| Codex | 选 Codex | 合并含 `url` 的 TOML，重载工具 | 授权后问今天的课程 |
| 反重力 | 选反重力 | 合并含 `serverUrl` 的 JSON | 浏览器授权后查询课程 |
| DSH | 选 DSH | 添加 `streamable-http` 配置并加载 | 客户端支持 OAuth 时授权，否则使用密钥管理器注入令牌 |
| Claude Desktop | 选 Claude Desktop | 合并含 `url` 的配置 | 重载并按提示登录 |
| Claude Code | 选 Claude Code | 执行远程 HTTP 添加命令 | 用 `/mcp` 完成授权 |
| Cursor | 选 Cursor | 点「在 Cursor 中添加」 | 连接并查今日课程 |
| VS Code | 选 VS Code | 点击添加或合并含 `type: http` 的 mcp.json | 启动服务并授权 |
| 通用 HTTP | 选通用 HTTP | 粘贴地址，启用 Streamable HTTP | 浏览器授权后查询 |

```mermaid
flowchart LR
  A[Codex / 反重力 / DSH] --> B[合并配置并加载] --> C[授权后查询今日课程]
  D[Claude Code] --> E[复制命令并查看 /mcp] --> C
  F[Cursor / VS Code] --> G[点添加并核对安装提示] --> C
  H[Claude Desktop] --> I[合并配置或选择本机扩展] --> J[按所选方式登录验证]
  K[通用 HTTP] --> L[粘贴 Streamable HTTP 地址] --> C
```

### 授权与计时

优先选 OAuth。每次授权可设 15–480 分钟。仅对不支持 OAuth 但可安全配置 Bearer 请求头的客户端，在「管理授权与个人访问令牌」选择权限与时长。令牌只显示一次，保存在客户端密钥管理器，勿发到聊天或写入 URL。网关只保留令牌摘要，最多 5 个，单进程内存存储。撤销、授权到期、登录失效或网关重启后不能继续访问。两种方式都不允许远程代确认。

部署方仅在已核对正式附件后设置 MCP_BUNDLE_VERSION（纯 x.y.z），否则下载入口指向稳定版列表。30 秒目标从已登录成员打开接入中心起，至首次查询成功为止，包含本人选择、客户端重载与授权，按端记录耗时。离线演示与脚本耗时不能代替真人计时。

### 工具用法

可用 member_names、group_names 准备布置或分配草稿。分配将替换执行名单。重名时先核对公开的小组归属，未提供可靠年级时不推断。模糊匹配只返回候选。日期按 Asia/Shanghai 处理，周五指本周五，跨周请说下周五。截止时间要给出具体时刻。只看待办标题和期限时用 list_tasks(compact=true)，验收前另查详情。


### 稳定版发布前提

1. 先部署并验收远程服务，核对 OAuth 发现文档和正式站域名。为 GitHub 仓库的 `market-sync.yml` 与 `pypi` 环境配置 PyPI Trusted Publisher。限制可发布的标签和环境权限。
2. 完成验收后统一更新项目版本、锁文件、业务版本和 Registry 候选清单。只有正式版 vX.Y.Z 标签可以启动稳定发布，开发版和候选版不进入此通道。
3. 工作流从 main 检查标签归属与版本，生成并测试发行包，再依次核验 PyPI、Release 附件和 Registry。已存在的文件必须匹配 SHA-256，发生冲突暂停发布。手工 dry_run 只演练当前稳定版，不创建发布。第三方聚合站收录要另行回查。

参考 [MCP Registry 远程服务](https://modelcontextprotocol.io/registry/remote-servers)、[PyPI Trusted Publishing](https://docs.pypi.org/trusted-publishers/using-a-publisher/) 和 [Claude Code 接入说明](https://code.claude.com/docs/en/mcp)。
