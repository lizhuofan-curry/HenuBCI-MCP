# 从不同 AI 客户端接入 HenuBCI

[开发版单选确认与客户端适配器](INLINE.md) · 仅在明确选择 `pair --inline` 后使用。下文原配对方式仍然有效。

在已安装的独立目录里选一条命令。默认使用服务名 `henubci_preview`。命令只向终端打印配置，包含本机绝对路径。只合并该服务，保留其他配置。若已有同名服务，请先解决命名冲突。移动安装目录后重新生成配置。

```sh
./henubci.command --demo config --client antigravity --profile meeting,evidence
./henubci.command --demo config --client dsh --profile meeting,evidence
./henubci.command --demo config --client codex --profile meeting,evidence
./henubci.command --demo config --client claude --profile meeting,evidence
./henubci.command --demo config --client cursor --profile meeting,evidence
./henubci.command --demo config --client vscode --profile meeting,evidence
./henubci.command --demo config --client generic --profile meeting,evidence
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
./henubci.command --demo config --client dsh --profile meeting,evidence > "$qa_dir/henubci.yml"
dsh headless --patch "$qa_dir/henubci.yml" --dump-config | grep -F henubci_preview
```

正常启动测试会话时只携带同一份 `--patch` 参数，去掉 `--dump-config`。不要重复添加。检查配置只能证明插件参数已合并，仍需验证工具调用。

## 用同一组问题验收

1. 执行 `./henubci.command --demo catalog --profile meeting,evidence`。客户端中仅计这个服务，应有 18 个不同工具。不同客户端可能给工具加前缀。
2. 在支持 Skill 的宿主中把单独解压的 `henubci` 文件夹放入测试技能目录。确认宿主读到 `SKILL.md` 正文。不支持 Skill 的宿主仍可直接调用 MCP。
3. 明确要求「仅用 HenuBCI 模拟数据，给成员 2 找 90 分钟净空闲，再查任务 #7 的时间线」。核对来源和任务编号。终端可用以下命令交叉检查。

```sh
./henubci.command --demo doctor --profile meeting,evidence --client-tool-count 18 --json
./henubci.command --demo meeting --members 2 --minutes 90 --basis net --json
./henubci.command --demo timeline 7 --json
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

对于已有操作编号的草稿，交接结果包含 `operationId` 和供本人参考的 `terminal.review`、`terminal.reject`。先查 `get_operation_status`。若仍为 `pending`，由本人打开可信安装目录，核对完整操作编号后自行决定。确认前保留原登录连接。不要把模型的工具调用许可当成业务许可。上传、清理和教务同步没有可供此步骤使用的草稿编号，不能用文件编号替代。详见[本人确认](TASKS.md)。

DSH 使用账号登录时，请在已登录的会话中加载 MCP 补丁。默认 headless 配置可能选择 API Key 通道。遇到 `MISSING_CREDENTIAL` 先核对模型提供方，不要把密钥写进 MCP 配置；打印配置不能验证模型登录。

## 真实操作的边界

移除 `--demo` 后才可连接本人的本机登录服务。基础分组不含任务写入工具，部分工具可改变本机缓存或关注记录。只有本人明确授权时才选用诸如 `config --client antigravity --tasks --profile assign,delivery` 的配置，任务模式需要单独登录和业务权限。工具授权与业务确认分开。原生表单需要宿主支持交互且已配对。无法使用时，由本人通过独立终端或网站核对同一操作编号。只认原操作的 `done` 回执，禁止把配对码、密码或令牌交给模型。参见[业务指南](BUSINESS.md)。
