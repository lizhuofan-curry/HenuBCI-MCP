# 从不同 AI 客户端接入 HenuBCI

> [首页](../../README.md) / [文档总索引](../README.md)

## 推荐方式：直接连接远程服务

正式服务部署后，用户不需要安装本地 MCP。登录网站的「AI 接入中心」，选择客户端并复制远程配置。客户端通过 Streamable HTTP 连接，支持 OAuth 时在浏览器授权。仅支持固定请求头的 DSH 版本见[凭据设置](CONNECT.md#dsh-凭据设置)。

| 客户端 | 远程配置字段 |
| --- | --- |
| Codex | `url` |
| 反重力 | `serverUrl` |
| DSH | `transport: "streamable-http"` 与 `url` |
| VS Code | `type: "http"` 与 `url` |
| Cursor | `url` |
| Claude Desktop | 自定义连接器中粘贴地址，需预登记回调 |

连接后先问“今天有哪些课？”。回答应标明北京时间、来源和缺口。dev6 远程接入默认仅支持查询。客户端必须支持 OAuth，或能从密钥管理器安全注入 Bearer 令牌。令牌不写入配置、URL 或聊天。

当前开发版的远程 gateway 尚未部署到正式站点。网站开关关闭时，接入中心只显示离线演示，不要把本机地址分享给其他人。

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
