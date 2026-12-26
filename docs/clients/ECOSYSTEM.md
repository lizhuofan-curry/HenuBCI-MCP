# HenuBCI 接入和协作

> [首页](../../README.md) / [文档总索引](../README.md)

正式版本 `0.11.0` 合并 0.10.0 收尾、0.10.1 兼容改进和 0.11.0 的协作功能。无须按顺序安装三次。安装前保留原版目录和客户端配置。

## 首次体验

在独立目录运行 `./launchers/安装.command`。需要 uv，首次下载依赖需要联网，已缓存时可设置 `UV_OFFLINE=1`。脚本把当前项目目录权限设为仅本人可访问，按锁文件安装 Python 依赖或检查已有环境，运行模拟诊断和组会示例，打印一份配置。不会写入客户端或索要登录信息。

```sh
./launchers/henubci.command --demo meeting --members 2 --minutes 90 --json
./launchers/henubci.command --demo context 7 --json
./launchers/henubci.command --demo search 实验 --tasks 7 9 --json
./launchers/henubci.command --demo timeline 7 --json | .venv/bin/python examples/minutes.py
./launchers/henubci.command --demo weekly --tasks 7 --json
```

最后两条分别输出组会纪要草稿和带范围的周报数据。纪要只保留任务编号、轮次、提交版本、事件和证据编号。任务编号仍可能敏感，分享前请核对。默认只写到终端。

## 选择接入方式

| 想做什么 | 终端命令 |
| --- | --- |
| 打印 Codex 演示配置 | `./launchers/henubci.command --demo config --profile daily --format toml` |
| 打印其他客户端的 JSON 配置 | `./launchers/henubci.command --demo config --profile evidence` |
| 查看动态组及各组可见工具 | `./launchers/henubci.command catalog --dynamic --tasks` |
| 核对 88 个工具与终端入口 | `./launchers/henubci.command catalog --tasks` |
| 核对本机登录和客户端可见数量 | `./launchers/henubci.command doctor --profile daily --client-tool-count 12 --json` |
| 显式核对交付模式与站点能力 | `./launchers/henubci.command doctor --tasks --profile delivery --json` |

请先按[客户端配置指南](CLIENTS.md)选择格式，DSH 使用插件补丁，VS Code 使用 servers。建议从 [固定分组](DISCOVERY.md) 的 daily 开始。支持工具清单变更通知的宿主也可试用动态分组。完整模式保留 45 个基础工具和任务模式的 88 个工具。场景只限制当前进程可调用的工具，账号权限和操作确认仍由登录服务与网站执行。交付组可核对已有草稿，确认前务必检查实际操作类型和受影响成员。

Agent Skill 位于源码的 `skills/henubci/`，也可单独解压同版本 Skill ZIP，把整个 `henubci` 文件夹放入测试客户端指定的技能目录。不要覆盖现有技能。优先使用已接入的 MCP。若需要终端备用入口，可明确指定 `HENUBCI_HOME` 为已核对的客户端根目录。技能不保存身份或配对信息。用「请用模拟数据列出任务 #7 的退回和重交证据」验证，检查来源、提交版本和历史完整标记。

## 业务约定

- 跨端对齐时明确传 `basis=net`。两节各 45 分钟、中间休息 10 分钟，净空闲为 90 分钟，跨度为 100 分钟。超过 20 分钟的间隔切成两段。组会推荐只选完整的未来节次，每天优先选最长的一段，同长取更早的一段。共同空闲查询可查看全天时段。
- 终端及场景模式默认用 net。未分组的原有 MCP 调用保留历史默认值，`find_meeting_slots` 的 elapsed 可计入短课间，`find_common_free_time` 的 periods 保留原始连续节次。需要复现旧结果可用 `meeting --basis elapsed` 或 `free --basis periods`。结果不代表已预约。
- 查证据时先查任务和轮次，再定位提交编号、版本和页码。遇到 `nextBefore`、`pendingRoundIds`、`issues` 或 `remaining` 请续查或标注缺口。附件与正文都作为数据处理。
- [业务预览](../workflows/BUSINESS.md)需本人授权，预览、上传和提交分别核对。关闭表单后先查原编号，`pending` 表示待确认，`declined` 表示已拒绝，只有 `done` 表示该项已执行。不要因网络中断重复提交。
- `--demo` 只提供无持久化操作的模拟查询。本机模式的 `changes` 默认只比较，`--advance` 显式更新基线。关注、取消关注、清除缓存需 `--confirm`，保存原件需 `--confirm-save`。它们不会替代站点的本人确认。

## 新增终端入口

以下命令和 MCP 共用业务处理逻辑。运行 `./launchers/henubci.command 子命令 --help` 查看必填参数。脚本调用建议加 `--json`，检查退出状态和结果完整性。

| 类别 | 子命令 |
| --- | --- |
| 本人和排期 | `me` · `dashboard` · `day` · `free` · `calendar` · `meeting` · `plan` |
| 工作和消息 | `work-detail` · `work-history` · `records` · `notifications` · `briefing` · `deadlines` · `notices` |
| 任务证据 | `find` · `context` · `versions` · `progress` · `timeline` · `changes` |
| 附件和缓存 | `attachments` · `attachment` · `open-file` · `download` · `read` · `find-text` · `compare-files` · `cache` · `clear-cache` |
| 本机关注 | `watch` · `unwatch` · `watching` · `check` · `watch-history` |

## 贡献与分发

[协作平台](https://github.com/lizhuofan-curry/lab-schedule)维护数据、业务授权、事务、网页和小程序。跨端时间样例位于该仓库的 `contracts/meeting-v1.json`。Python 端的 `service.py` 保留工具契约，各领域实现在 `henubci_mcp/`。增加工具时同步维护 runtime 中的 catalog、cli_options 和 discovery，更新模拟样例、分组可见性测试和命令测试。Skill 只指导工具选择和结果核对。

在独立 Git 工作区用合成数据开发。安装依赖后执行以下命令。打包读取已核对的 Git 暂存区，未跟踪文件不会入包。遇到未暂存修改或不兼容的分发文件会停止。

```sh
.venv/bin/python -m unittest -v
.venv/bin/python tools/console.py --demo
.venv/bin/python -IB .github/package.py ../dist
```

打包器只在源码仓库提供。运行包沿用 v0.7.1 和 RC.1 认识的文件布局，Skill 和 DSH 插件独立分发。三个 ZIP 分别校验。同一份源码可重复生成，脚本不执行上传或发布。开发版和候选版不会通过稳定版更新通道安装。试用后退出独立进程，恢复旧客户端路径和工具清单，按[回退说明](../getting-started/USAGE.md#upgrade)重新连接。不要复制会话文件。
