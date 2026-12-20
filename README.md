<div align="center">

# HenuBCI MCP · v0.9.0-rc.1 预发布版

**在 AI 客户端或终端准备任务、分组、附件、工作记录、课表及消息操作，由本人在可信客户端、独立终端或网站逐项确认。**

[![Offline tests](https://github.com/lizhuofan-curry/HenuBCI-MCP/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/lizhuofan-curry/HenuBCI-MCP/actions/workflows/tests.yml)
[![GitHub Release](https://img.shields.io/github/v/release/lizhuofan-curry/HenuBCI-MCP?label=Release&color=156f61)](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/latest)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-356dba)
![stdio](https://img.shields.io/badge/MCP-stdio-454b59)
[![MCP Badge](https://lobehub.com/badge/mcp/lizhuofan-curry-henubci-mcp?style=flat)](https://lobehub.com/mcp/lizhuofan-curry-henubci-mcp)

[📦 最新稳定版](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/latest) · [🧪 v0.9.0-rc.1 预发布](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/tag/v0.9.0-rc.1) · [安装与回退](docs/USAGE.md#upgrade)

</div>

**macOS / Linux · Python 3.11+ · 本机 stdio**　默认 43 项基础工具，任务模式共 83 项。

[个人业务、组合操作与终端示例](docs/BUSINESS.md) · [网站能力对照](docs/CAPABILITIES.md) · [远程身份核验与限制](docs/REMOTE-AUTH.md)

**手机查任务**　已部署[手机只读服务](mobile/README.md)的站点可在浏览器打开本站的 `/my-tasks`。用成员账号登录，查看待交、24 小时内截止和待我验收。无需在手机安装客户端，电脑可以关机。该入口与下面的本机版分开部署。

**Claude 手机端**　[连接与授权指南](mobile/CLAUDE.md) · 使用本站 `/ai/mcp` 查询本人任务、核对执行人、生成布置预览和查询回执。发布由本人在独立网站会话中确认。

## 从 MCP 市场安装

[稳定版 v0.8.0 的 5 个模板和 4 份参考资料](docs/GUIDES.md) · [LobeHub 一键模拟体验](https://lobehub.com/mcp/lizhuofan-curry-henubci-mcp)

安装 uv 后可用下面的命令启动模拟 stdio 服务。首次联网下载，固定使用稳定版，无需账号。查询本人数据请按下方步骤安装到独立目录。

```sh
uvx --isolated --python 3.12 --from henubci-mcp@https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/download/v0.8.0/HenuBCI-MCP-v0.8.0.zip henubci-mcp --demo
```

[最新稳定版和安装包](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/latest) · [官方 Registry 最新版本](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.lizhuofan-curry%2Fhenubci-mcp/versions/latest) · [维护者发布与自动同步](docs/RELEASE-SYNC.md)

以下以 v0.8.0 为例，安装时以最新正式 Release 为准。市场条目可能滞后。每位使用者在自己的 Mac 或 Linux 电脑上安装，本地运行，不提供公共远程地址。

**可选 MCPB 安装**　支持 MCPB 0.4 和 uv 的客户端可在[稳定版发布页](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/latest)下载同名 `.mcpb` 和 `.mcpb.sha256`。把示例版本号替换成下载的版本号，在下载目录用 `shasum -a 256 -c HenuBCI-MCP-v0.8.0.mcpb.sha256` 校验，Linux 可用 `sha256sum -c`。导入后默认启用本人查询。客户端须能找到 uv，首次运行需要安装 Python 3.12 及锁定的依赖。请在客户端实际安装的扩展目录内运行 `uv run --locked --python 3.12 control_center.py` 并保持窗口开启。该目录应仅本人可读写和进入（700）。如果无法定位、设置权限或写入，建议使用稳定版 ZIP。更新或卸载前先备份个人文件，不要分享用过的安装目录。

| v0.8.0 使用方式 | 控制中心 | 客户端启动参数 |
| --- | --- | --- |
| 离线体验 | 无需登录 | `server.py --demo`，仅模拟数据 |
| 本人查询 | 在同一安装目录登录并保持开启 | `server.py`，43 项基础工具 |
| 任务预览 | 用 `--tasks` 启动并登录 | `server.py --tasks`，共 54 项，网站确认后查回执 |

客户端命令使用安装目录下 `.venv/bin/python` 的绝对路径，参数中的 `server.py` 也要使用绝对路径。登录仅在本机控制中心完成。请勿把密码或 Cookie 写入客户端配置。下文介绍候选版的新增能力。

## 🤖 在 AI 客户端里使用

| 想做什么 | 可以这样说 |
| --- | --- |
| 安排工作 | 查本周课表和待交任务，找两个连续 60 分钟的空档。 |
| 布置与分配 | 核对我选的两位成员，让他们分别整理记录和复核，生成明天 18 点截止的任务预览。 |
| 提交成果 | 把我刚上传的附件和这段说明放入本轮提交预览，告诉我将提交第几版。 |
| 验收与完成 | 列出我能验收的最新成果，检查通过后是否会自动完成。 |
| 重新开启 | 先核对我能否重开任务，预览新一轮执行名单、分工和截止时间，告诉我会通知几人。 |
| 跟进变化 | 搜索我指定的任务附件，标出来源和页码，再汇总本周提交与验收情况。 |
| 维护个人数据 | 用本周进度起草工作记录，列出会改动的内容，等我核对。 |
| 合并预览 | 把两个不同任务的截止时间调整放进同一份预览，列出原时间和新时间。 |
| 小组管理 | 查看我能管理的小组，预览成员调整，告诉我会影响哪些进行中的任务。 |
| 综合编辑 | 先读当前要求、名单、附件和分工，整理一份完整替换预览，提示是否会开新轮。 |
| 课表与附件 | 列出我未关联的附件，先不要删除。导入课表时先说明现有课程会有哪些变化。 |

## 🔐 在对话里核对草稿

在支持 MCP 表单的客户端中，配对后可逐项核对任务及预计影响。先在第二个终端运行 `./henubci.command pair`，独立登录并按提示核对配对码。仅限信任客户端且确保每次都由本人填写表单时启用。可选 `pair --quick` 仅简化新增本人工作记录、标记已读两类单项操作，仍需本人勾选。关闭配对窗口即可停止。没有表单时，请使用终端 `decide` 或网站。

[查看确认、拒绝、上传和回执示例](docs/TASKS.md#approval)

## 🚀 第一次使用

日常使用推荐[最新稳定版](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/latest)。试用候选版请在预发布页下载同名 ZIP 和 SHA-256 校验文件，校验后解压到独立目录，保留原客户端配置。进入源码根目录，用 [uv](https://docs.astral.sh/uv/getting-started/installation/) 安装依赖。

> 新版确认和业务工具需要[配套网站接口](https://github.com/lizhuofan-curry/lab-schedule/pull/20)。请先检查 `permissions`，旧站可继续用原有的浏览器确认。远程 OAuth 试验端只返回绑定身份，不提供远程业务写入。

```sh
chmod 700 .
uv sync --locked --python 3.12
.venv/bin/python control_center.py --demo
```

无需账号即可体验模拟查询。按 `b` 看简报，`w` 看周报，`8` 查单项工具。**从 v0.6.0 升级请手动下载**，旧版更新器不识别新版分目录结构。保留旧目录和客户端配置，详见[升级与回退](docs/USAGE.md#upgrade)。

## 📝 开启任务操作

1. 确认站点已支持任务预览。在项目目录运行 `./控制中心.command --tasks`，按 `1` 核对地址并登录，保持窗口开启。
2. **终端**按 `t` 输入 `permissions`，或在另一终端运行 `./henubci.command --help`。**AI 客户端**用同一目录的 Python 启动 `server.py --tasks`，也可在 Mac 运行 `./Codex查询.command` 选 `3`。
3. 查看预览后，本人在所选确认渠道核对账号、名单、正文、版本及通知范围，选择确认或拒绝。只有回执为 `done` 才表示已执行。

> 预览会将草稿发送至网站，10 分钟内有效。附件由本人在终端或网站选取并单独确认上传。禁止把凭据交给 AI 或让 AI 代为确认。普通登录与模拟模式不会启用任务操作。

[任务工具与终端示例](docs/TASKS.md) · [Codex 和 JSON 配置](docs/USAGE.md#client) · [43 项基础工具](docs/USAGE.md#tools) · [图形中心](docs/USAGE.md#desktop) · [远程授权设计](docs/REMOTE-AUTH.md)

## 🗂️ 仓库结构

| 位置 | 内容 |
| --- | --- |
| 根目录 | MCP 服务、登录、终端和桌面启动入口，依赖锁文件及双击脚本 |
| [tasks](henubci_mcp/tasks/) | 任务预览、回执、关注与变化追踪 |
| [schedule](henubci_mcp/schedule/) | 课表排期、周报及工作统计 |
| [attachments](henubci_mcp/attachments/) | 附件预览、全文检索、OCR 与本机缓存 |
| [runtime](henubci_mcp/runtime/) · [ui](henubci_mcp/ui/) | 版本更新、调用统计与可选桌面界面 |
| [macos](macos/) · [examples](examples/) | Apple Vision 和离线模拟数据 |
| [tests](tests/) · [docs](docs/) | 回归测试与使用文档 |

安装依赖后运行 `.venv/bin/python -m unittest -v` 和 `.venv/bin/python console.py --demo`。真实账号需要兼容的 HenuBCI 站点。测试使用模拟数据，不会操作正式任务。
