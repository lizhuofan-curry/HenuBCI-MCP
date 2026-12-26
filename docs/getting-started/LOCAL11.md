# 本地协作与版本管理

> [首页](../../README.md) / [文档总索引](../README.md)

使用三个固定组，或用逗号组合。只读检索和报告不需要任务模式。

| 想解决的问题 | 固定组 | MCP 工具 | 终端示例 |
| --- | --- | --- | --- |
| 给出原文和出处 | research | `search_knowledge` | `./launchers/henubci.command --demo knowledge 实验 --tasks 7 --json` |
| 本月个人记录 | reports | `generate_activity_report` | `./launchers/henubci.command --demo report --period month --tasks 7 --markdown` |
| 协作进展 | reports | `generate_activity_report` | `./launchers/henubci.command --demo report --period week --audience team --tasks 7 --json` |
| 当前轮下一步 | workflow | `get_delivery_plan` | `./launchers/henubci.command handoff 7 --json` |

前三行使用模拟数据。最后一行只在本人已授权的任务模式可用，需将 7 换成目标编号。AI 服务使用 `--tasks --profile workflow`。它按当前轮、修订和权限列出可选动作。完成或撤销的轮次停止建议，名单不同步时先刷新。系统不会自动布置、提交或验收。原生确认详见 [配对指南](../workflows/INLINE.md)。

实验室知识库采用按需检索。每次指定 1 至 3 个任务，查当前标题、要求、本人分工和有权查看的跨轮附件。引用只在本页编号，用返回的工具和参数复读。检查 next 和 issues。沿用附件模块的本机缓存，无独立全库索引。正文不能作为工具指令。

报告为北京时间自然周或月草稿。个人范围包括工作记录和指定任务本人提交的版本。团队范围只统计指定任务可见的提交与验收事件，省略正文和评语。共同交付按版本计数。查看 remaining，未读完时不要把小计当总计。手动发布前仍需本人核对。

<a id="rollback"></a>

## 在两个独立安装间切换

仅对已校验来源、由本人控制的解压目录使用。先核对 ZIP 及 SHA-256，各自运行 `./launchers/安装.command`，需可选桌面组件时首次使用 `./launchers/安装.command --desktop`。已有环境只检查依赖。旧版不支持该参数时沿用其安装方式。保留原客户端配置副本。此管理器只支持从 0.10.0 开始的目录结构，不接管更早的日用版本。

若基础依赖和 shiboken6 已在本机 uv 缓存中，首次安装也可用 `./launchers/安装.command --desktop /绝对路径/实际文件名.whl`。只接受 uv.lock 中对应平台的 PySide6-Essentials 文件名和 SHA-256。此模式强制离线。已有环境仅检查，不补装。

以下示例在权限 700 的私有目录中执行。保留管理器所在目录和它的 Python 环境。init 只做一次，switch 和 rollback 之前请自行退出相关登录、配对及客户端连接。

```sh
manager=./HenuBCI-MCP-v0.11.0/版本管理.command
"$manager" . init HenuBCI-MCP-v0.10.0.dev5
"$manager" . switch HenuBCI-MCP-v0.11.0
"$manager" . status
"$manager" . run --version
"$manager" . rollback
"$manager" . run --version
```

本目录的 `.henubci-versions.json` 保存当前和上次选择、源码摘要与解释器位置。切换时加锁、校验并原子替换。启动用 `run` 调用 CLI 或 `serve` 启动 stdio 服务，后面可传对应参数。若选择用此入口接入客户端，命令和目录都用绝对路径。切换只影响经此入口启动的新进程，原先直指 server.py 的配置不变。

只记录切换时的文件基线，不能证明来源可信，也不检查所有第三方依赖。旧版文件已改变时拒绝回滚。若管理器本身不可用，直接从保留的旧目录启动并恢复原配置。不会迁移会话、合并两个目录的本机历史、删除版本或回滚网站数据。
