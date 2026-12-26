# 从不同 AI 客户端接入 HenuBCI

> [首页](../../README.md) / [文档总索引](../README.md)

## 直接连接远程服务

> **本地实验，尚未上线。** 本页描述 v0.13.0 发布后在隔离环境开发的功能。正式版用户请以所连网站实际开放的入口和权限为准。

登录网站的「AI 接入中心」，选择客户端。Codex、反重力可[复制接入指令](CONNECT.md#paste)给有本机配置权限的助手，也可按下表手动设置。客户端通过 Streamable HTTP 连接，支持 OAuth 时在浏览器授权。仅支持固定请求头的 DSH 版本见[凭据设置](CONNECT.md#dsh-凭据设置)。

| 客户端 | 远程配置字段 |
| --- | --- |
| Codex | `url` |
| 反重力 | `serverUrl` |
| DSH | `transport: "streamable-http"` 与 `url` |
| VS Code | `type: "http"` 与 `url` |
| Cursor | `url` |
| Claude Desktop | 预填或手动添加自定义连接器，需预登记回调 |
| ChatGPT | 在插件页添加地址，选择 OAuth，需预登记回调 |
| Claude Code | 复制接入中心的 HTTP 添加命令 |
| Gemini CLI、Qwen Code | `mcpServers` 中的 `httpUrl` |
| Kimi Code CLI | `/mcp-config` 或在 `mcp.json` 中合并配置 |
| OpenCode V2 | `mcp.servers` 中的 `type: "remote"` 与 `url` |
| 通用 HTTP | 粘贴地址，选择 Streamable HTTP |

连接后先问“今天有哪些课？”。回答应标明北京时间、来源和缺口。远程接入默认仅支持查询。仅在本人单独授权时，允许受信任的客户端[在对话中布置任务](CONNECT.md#可用权限)。客户端必须支持 OAuth，或能从密钥管理器安全注入 Bearer 令牌。令牌不写入配置、URL 或聊天。

网站开关关闭时，接入中心只显示离线演示，不要把本机地址分享给其他人。

### DSH 远程插件

成员可使用[实验室索引或本站 ZIP](CONNECT.md#dsh-凭据设置)。维护者可按[只读插件分发说明](../maintainers/DSH-MARKET.md)生成索引，也可在 MCP 源码目录用 Node.js 离线导出站点插件。替换示例域名，每次指定一个尚不存在的目录。以下为常规站点示例，受信 HTTPS 隔离站在命令末尾加 `--trial`。

```sh
node adapters/dsh/export-remote.mjs https://gateway.example.org ./henubci-read
node adapters/dsh/export-remote.mjs https://gateway.example.org ./henubci-chat --chat
```

导出目录含远程 MCP 配置、Skill 和说明，不含访问令牌。先在 DSH 凭据管理器设置与模式匹配的凭据，再通过插件管理器加载目录。首次推荐查询版。只在切换同一站点的权限模式时停用该站点的旧版本。保留其他站点和客户端的连接，勿同时导入补丁和插件。下文的本机安装与模拟步骤可跳过。

维护者修改 `adapters/dsh/remote/` 内的 Skill 或加载模块后，在 MCP 根目录用 Node.js 22.18 或更新版本同步到配套网站。以下命令假定两仓分别位于同一父目录中的 `mcp` 与 `site`。先核对网站副本路径与依赖，`--write` 会更新生成文件，`--check` 会载入网站导出器并核对插件内容。

```sh
node adapters/dsh/sync-remote.mjs --write ../site/web
node adapters/dsh/sync-remote.mjs --check ../site/web
```

## 本机对话摘要

在同一安装目录登录一次，保持登录窗口开启。按客户端任选一条命令生成配置。只合并对应的服务项，不需要再启动任务登录窗口。

```sh
./launchers/henubci.command config --client codex --tasks --profile chat
./launchers/henubci.command config --client dsh --tasks --profile chat
./launchers/henubci.command config --client antigravity --tasks --profile chat
```

只使用 `chat` 分组时，本版提供 82 项工具，包括查询、准备草稿、等待和查回执。不会注册配对或任务表单。客户端可能单独询问是否允许调用工具。本机可在登录时输入 `CHAT` [授权对话执行](../workflows/TASKS.md#对话执行)。启用后，AI 可直接发布或拒绝该连接新建的任务或公告。网站无法核实是否本人输入。未授权时从摘要打开网站确认页。详见[摘要与状态](../workflows/TASKS.md#对话内摘要格式)。

## 离线查询示例

在已安装的独立目录里选一条命令。默认使用服务名 `henubci_preview`。命令只向终端打印配置，包含本机绝对路径。只合并该服务，保留其他配置。若已有同名服务，请先解决命名冲突。移动安装目录后重新生成配置。

```sh
./launchers/henubci.command --demo config --client antigravity --profile meeting,evidence
./launchers/henubci.command --demo config --client dsh --profile meeting,evidence
./launchers/henubci.command --demo config --client codex --profile meeting,evidence
./launchers/henubci.command --demo config --client claude --profile meeting,evidence
./launchers/henubci.command --demo config --client cursor --profile meeting,evidence
./launchers/henubci.command --demo config --client vscode --profile meeting,evidence
./launchers/henubci.command --demo config --client generic --profile meeting,evidence
```

| 客户端 | 如何使用输出 |
| --- | --- |
| [Antigravity / 反重力](https://antigravity.google/docs/mcp/) | 在 MCP 配置的 `mcpServers` 下合并该服务。用 CLI 时可通过 `agy mcp list` 核对是否启用。 |
| DSH / DeepSeek Harness | 输出是 YAML 兼容的 JSON 补丁，向插件列表插入一个 `@deepseek-ai/dsh-mcp-client` 实例。按下文临时加载。 |
| Codex | 将 TOML 服务段加入独立测试配置。重新建立会话。 |
| Claude Code、Cursor、通用 JSON | 适用于支持 `mcpServers` 和本地 stdio 的客户端。只复制服务节点到对应区域。 |
| [VS Code](https://code.visualstudio.com/docs/copilot/reference/mcp-configuration) | 合并到 `mcp.json` 的 `servers`，保留 `type: stdio` 和已有的 inputs。 |

## DSH 的临时配置

在安装了 MCP 客户端插件并支持 `--patch` 的 DSH 中，以下命令使用临时文件检查配置合并。不要把完整配置发到聊天或提交到仓库。

```sh
qa_dir=$(mktemp -d) || exit 1
./launchers/henubci.command --demo config --client dsh --profile meeting,evidence > "$qa_dir/henubci.yml"
dsh headless --patch "$qa_dir/henubci.yml" --dump-config | grep -F henubci_preview
```

正常启动测试会话时只携带同一份 `--patch` 参数，去掉 `--dump-config`。不要重复添加。检查配置只能证明插件参数已合并，仍需验证工具调用。

## 用同一组问题验收

1. 执行 `./launchers/henubci.command --demo catalog --profile meeting,evidence`。客户端中仅计这个服务，应有 18 个不同工具。不同客户端可能给工具加前缀。
2. 在支持 Skill 的宿主中把单独解压的 `henubci` 文件夹放入测试技能目录。确认宿主读到 `SKILL.md` 正文。不支持 Skill 的宿主仍可直接调用 MCP。
3. 明确要求「仅用 HenuBCI 模拟数据，给成员 2 找 90 分钟净空闲，再查任务 #7 的时间线」。核对来源和任务编号。终端可用以下命令交叉检查。

```sh
./launchers/henubci.command --demo doctor --profile meeting,evidence --client-tool-count 18 --json
./launchers/henubci.command --demo meeting --members 2 --minutes 90 --basis net --json
./launchers/henubci.command --demo timeline 7 --json
```

固定组合在连接时一次列出所有所选工具。仅当宿主能在同一轮中更新工具清单时，才建议试用 [动态切组](DISCOVERY.md)。遇到旧列表时，换回固定组并重连，不重复发起业务操作。

## 客户端声明支持表单，为什么没有弹窗

客户端的工具调用许可、MCP 表单、本人业务决定是三个独立步骤。请以当前连接的实际回执为准。反重力 ACP 和 Claude Code 打印模式在本地测试时都声明支持表单，但配对请求返回了取消。DSH 0.2.2-rc.5 的 MCP 插件未声明表单支持。不同前端、登录方式和版本可能有不同表现。

| 返回原因 | 本人下一步 |
| --- | --- |
| `form_unavailable` | 该连接无可用表单。跳过配对，改在独立终端或网站核对原草稿。 |
| `pair_not_started`、`not_paired` | 如当前客户端能显示可信表单，可由本人在相同目录启动配对。否则改用独立终端。 |
| `pair_incomplete`、`pair_interrupted` | 未建立信任。不要把配对取消解释为拒绝业务。 |
| `form_interrupted`、`form_cancelled`、`preview_too_long` | 先查同一编号的回执，保持原草稿，避免重复提交。 |

对于已有操作编号的草稿，交接结果包含 `operationId` 和供本人参考的 `terminal.review`、`terminal.reject`。先查 `get_operation_status`。若仍为 `pending`，由本人打开可信安装目录，核对完整操作编号后自行决定。确认前保留原登录连接。不要把模型的工具调用许可当成业务许可。上传、清理和教务同步没有可供此步骤使用的草稿编号，不能用文件编号替代。详见[本人确认](../workflows/TASKS.md)。

DSH 使用账号登录时，请在已登录的会话中加载 MCP 补丁。默认 headless 配置可能选择 API Key 通道。遇到 `MISSING_CREDENTIAL` 先核对模型提供方，不要把密钥写进 MCP 配置；打印配置不能验证模型登录。

## 真实操作的边界

移除 `--demo` 后才可连接本人的本机登录服务。统一本机登录同时提供查询和任务摘要，客户端仍可用分组缩小工具目录。部分工具可改变本机缓存或关注记录。业务写操作仍需要本人明确确认。工具授权与业务确认分开。原生表单需要宿主支持交互且已配对。无法使用时，由本人通过独立终端或网站核对同一操作编号。只认原操作的 `done` 回执，禁止把配对码、密码或令牌交给模型。参见[业务指南](../workflows/BUSINESS.md)。
