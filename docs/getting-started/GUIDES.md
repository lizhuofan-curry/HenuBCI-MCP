# 一键体验、提示模板与参考资料

> [首页](../../README.md) / [文档总索引](../README.md)

v0.13.0 在本机完整模式提供下列五个模板。固定分组仅显示所需工具均可用的模板。动态分组保留快速上手和四份主题资料，以免客户端缓存失效的模板。

## 在本机运行模拟版

安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，确认客户端能找到 `uvx`。在 [LobeHub](https://lobehub.com/mcp/lizhuofan-curry-henubci-mcp) 选择 Python 一键模拟体验。首次启动需联网获取 GitHub 发布包、Python 3.12 和依赖。自动入口只接受 `--demo`，不会接入个人账号。

其他支持 stdio 的客户端也可使用下面的 v0.8.0 配置。为固定下载内容，可直接复制对应 Release 中 `lhm.plugin.json` 的 Python 选项内的 `connection`，其中还包含 ZIP 的 SHA-256。

```json
{
  "mcpServers": {
    "henubci-demo": {
      "command": "uvx",
      "args": ["--isolated", "--python", "3.12", "--from", "henubci-mcp@https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/download/v0.8.0/HenuBCI-MCP-v0.8.0.zip", "henubci-mcp", "--demo"]
    }
  }
}
```

终端直接启动后等待 MCP 客户端消息属于正常现象。试问「请用模拟数据帮我安排今天的工作」，应返回模拟标识。找不到命令时运行 `command -v uvx` 并将 command 改成绝对路径。若要使用真实账号，按[安装与登录指南](USAGE.md)在私有目录安装 ZIP 并开启同目录的控制中心，不要去掉 uvx 入口的模拟参数。

## 选择模板

在支持 MCP Prompts 的客户端选择服务模板。模板向模型提供工作步骤，获取模板本身不会执行任务。参数以字符串传入。

| 名称 | 适用场景 | 输入与范围 |
|---|---|---|
| daily_work_plan | 今日课程、待办、未读和七天截止排期 | 无 |
| weekly_report | 周一至周日的个人周报草稿 | 无，任务范围由用户指定 |
| task_review | 待验收队列、本轮提交与材料缺口 | 无，明确选择后查详情 |
| deadline_analysis | 按临期程度分析风险 | days 为 1–31，默认 7 |
| meeting_plan | 成员共同无课时段建议 | minutes 为 15–360，默认 60 |

## 引用资料

通过 MCP Resources 选择或附加以下只读 Markdown 文档。资料不含账号、课表或任务内容，读取无需登录。

| 地址 | 内容 |
|---|---|
| henubci://guide/start-here | 当前连接能力、提问示例与确认边界 |
| henubci://guide/briefing | 日期窗口、空档与简报口径 |
| henubci://guide/tasks | 待交、待验收与历史轮次 |
| henubci://guide/workflow | 从排期、提交到周报 |
| henubci://guide/permissions | 登录、预览与本人确认 |

客户端未提供模板或资源选择器时，仍可直接使用原有 Tools。模拟消息不得作为本人数据，工具查询失败不得当作空列表。
