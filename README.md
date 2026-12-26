<div align="center">

# HenuBCI MCP · v0.13.0

**在 AI 客户端直接查今日课表、任务和共同空闲；支持远程免安装查询、本机完整任务流与手机端查看。**

[![Offline tests](https://github.com/lizhuofan-curry/HenuBCI-MCP/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/lizhuofan-curry/HenuBCI-MCP/actions/workflows/tests.yml)
[![GitHub Release](https://img.shields.io/github/v/release/lizhuofan-curry/HenuBCI-MCP?label=Release&color=156f61)](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/latest)
[![License Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-356dba)
![stdio](https://img.shields.io/badge/MCP-stdio-454b59)
[![MCP Badge](https://lobehub.com/badge/mcp/lizhuofan-curry-henubci-mcp?style=flat)](https://lobehub.com/mcp/lizhuofan-curry-henubci-mcp)

[最新稳定版](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/latest) · [文档总索引](docs/README.md) · [远程接入](docs/clients/CONNECT.md) · [对话 Skill](https://github.com/lizhuofan-curry/HenuBCI-MCP/blob/main/skills/henubci/SKILL.md) · [配套网站](https://github.com/lizhuofan-curry/lab-schedule)

</div>

> **版本兼容**：`HenuBCI-MCP v0.13.0` ↔ [`lab-schedule` `main`](https://github.com/lizhuofan-curry/lab-schedule)（MCP Contract `v1.0`）

## 🧭 选择适合你的使用方式

| 使用方式 | 适用场景 | 是否需要本机安装 | 入口文档 |
| --- | --- | --- | --- |
| **远程免安装查询（dev6）** | 隔离环境验证中，成员在 AI 客户端只读查课表、任务与共同空闲 | 否 | [AI 接入中心](docs/clients/CONNECT.md) · [部署检查表](docs/maintainers/REMOTE-DEPLOY.md) |
| **本机完整版（stdio）** | 日常本人查询、任务草稿预览、回执追踪、附件检索与对话核对 | 是（macOS / Linux，Python 3.11+） | [安装与排障](docs/getting-started/USAGE.md) · [多客户端接入](docs/clients/CLIENTS.md) |
| **离线模拟体验** | 无需账号，快速体验工具调用与提示模板 | 仅需 `uv` 或源码目录 | [一键体验与模板](docs/getting-started/GUIDES.md) · [LobeHub](https://lobehub.com/mcp/lizhuofan-curry-henubci-mcp) |
| **手机端 / Claude 手机端** | 浏览器直达 `/my-tasks` 或 Claude 手机端接入 `/ai/mcp` | 否（电脑可关机） | [手机浏览器](mobile/README.md) · [Claude 手机端](mobile/CLAUDE.md) |

### 工作原理与安全确认闭环

```mermaid
flowchart LR
    AI["AI 客户端<br/>(Codex / Claude / Cursor / DSH / Antigravity)"]

    subgraph Remote["远程只读模式 (dev6)"]
        GW["站点远程 MCP 网关<br/>(/connect/mcp)"]
    end

    subgraph Local["本机完整模式 (stdio)"]
        SRV["server.py<br/>(45 基础 / 82 任务工具)"]
        CC["控制中心 & 登录桥接<br/>(control_center.py / connect.py)"]
    end

    WEB["HenuBCI 网站<br/>(课表 / 任务 / 附件)"]
    USER["本人确认<br/>(网站 / 终端 / 对话授权)"]

    AI -- "HTTPS + OAuth / 令牌 (只读)" --> GW --> WEB
    AI -- "本机 stdio" --> SRV --> CC --> WEB
    SRV -. "1. 提交草稿预览 (10 分钟有效)" .-> WEB
    USER -- "2. 核对名单与正文后确认" --> WEB
    WEB -. "3. 返回 done 回执" .-> SRV
```

> **安全边界**：密码与 Cookie 仅由本机控制中心或网站浏览器处理，绝不写入 AI 客户端配置；所有真实任务写入均须本人确认，以回执 `done` 为准。

---

## 🌐 远程查询（dev6）

> 当前仅在隔离环境验证，正式站尚未开放。管理员请先核对 [远程部署检查表](docs/maintainers/REMOTE-DEPLOY.md)。

成员在已启用的站点完成三步即可查询，无需启动本机控制中心：

1. 登录网站并打开「AI 接入中心」，选择所用客户端，将地址或配置加入 MCP 设置。
2. 在浏览器核对本人账号，授权「仅允许查询」或「业务查询」（使用固定请求头的 DSH 版本按 [客户端接入说明](docs/clients/CONNECT.md#clients) 保存个人令牌）。
3. 回到对话直接提问，确认回答来自本人账号；若出现「模拟数据」，请切换到本人授权连接。

**开箱即用的提问示例：**

- 今天有哪些课？按时间列出课程和教室。
- 未来 24 小时有哪些任务要交？按截止时间排序。
- 哪些成果在等我验收？请列出任务名称。

授权「业务查询」后还可询问“我和小林下周哪天能空出一小时？”（遇到重名会列出可见小组供核对；共同无课仅表示课表无冲突，不会发送邀请）。远程 dev6 为只读模式，不直接向网站发布任务。

<details>
<summary>开发者选项 · 在本机试用已预发布的 dev4</summary>

在 [预发布页](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/tag/v0.13.0.dev4) 下载源码，解压后运行 `uv run --locked python tools/console.py --demo`（v0.13 之前版本为 `console.py`）。可先查看 `henubci://guide/start-here` 中的提问示例和确认规则。自托管测试请配套使用 [网站预览版](https://github.com/lizhuofan-curry/lab-schedule/releases/tag/mcp-preview-v0.13.0.dev4) 并阅读 [部署检查表](docs/maintainers/REMOTE-DEPLOY.md)。

</details>

---

## 💻 本机完整版上手

日常稳定使用请从 [最新稳定版](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/latest) 下载同名 ZIP 与 `.sha256` 校验文件，解压到独立目录并保留原客户端配置。

> **升级提示**：本仓库在 v0.13 整理了目录结构（将 `.command` 启动器归入 `launchers/`、辅助工具归入 `tools/`、文档归入 `docs/` 子目录）。从旧版本（如 v0.6.0 ～ v0.11.x）升级请**手动下载并排安装到新目录**，勿使用旧版内置更新器直接覆盖。详见 [升级与回退](docs/getting-started/USAGE.md#upgrade)。

### 1. 安装依赖与离线自检

先安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，在项目根目录执行：

```sh
chmod 700 .
./launchers/安装.command
```

或手动同步锁定依赖并启动离线模拟控制中心：

```sh
uv sync --locked --python 3.12
.venv/bin/python control_center.py --demo
```

### 2. 模式与客户端启动参数

| 使用模式 | 控制中心要求 | 客户端启动参数（`server.py` 需使用绝对路径） |
| --- | --- | --- |
| **离线体验** | 无需登录 | `server.py --demo`（仅模拟数据） |
| **本人查询** | 在同一目录登录并保持开启 | `server.py`（45 项基础工具） |
| **对话摘要与任务操作** | 统一登录后与查询共用连接 | `server.py --tasks --profile chat`（共 82 项，含回执查询） |

- 客户端 `command` 请填写安装目录下 `.venv/bin/python` 的绝对路径；**切勿**将密码或 Cookie 写入客户端配置。
- 可通过 `--profile` 组合 17 个场景（如 `--profile meeting,evidence`），或在支持刷新工具列表的客户端启用 `--dynamic`。详见 [客户端接入指南](docs/clients/CLIENTS.md) 与 [按需加载与场景分组](docs/clients/DISCOVERY.md)。

### 3. 开启任务操作与本人确认

1. 运行 `./launchers/控制中心.command`，按 `1` 核对站点地址并登录，保持窗口开启。
2. **终端**：按 `t` 输入 `permissions`，或在另一终端运行 `./launchers/henubci.command --help`。**AI 客户端**：使用 `server.py --tasks --profile chat`（macOS 也可运行 `./launchers/Codex查询.command` 选 `2`）。
3. 预览草稿会发至网站（10 分钟内有效），由本人在确认渠道核对账号、名单、正文与通知范围后选择确认或拒绝；**只有回执为 `done` 才代表已执行**。
4. **对话内核对草稿（可选）**：网站启用后，统一登录时输入 `CHAT` 可授予本机 `--tasks --profile chat` 连接 15 分钟的布置授权，在对话中回复「确认 / 拒绝 / 暂缓」并核对原编号回执（详见 [任务操作与确认](docs/workflows/TASKS.md#对话执行) 与 [对话核对说明](docs/workflows/INLINE.md)）。

---

## 📦 离线模拟体验与 MCP 市场安装

安装 `uv` 后，无需账号即可用以下命令启动固定稳定版的模拟 stdio 服务：

```sh
uvx --isolated --python 3.12 --from henubci-mcp@https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/download/v0.11.0/HenuBCI-MCP-v0.11.0.zip henubci-mcp --demo
```

也可以在源码目录直接体验命令行工具与配置生成：

```sh
./launchers/henubci.command --demo meeting --members 2 --minutes 90 --json
./launchers/henubci.command --demo config --profile daily --format toml
```

<details>
<summary>可选 MCPB 安装与市场链接</summary>

- [最新稳定版和安装包](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/latest) · [官方 MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.lizhuofan-curry%2Fhenubci-mcp/versions/latest) · [LobeHub 一键体验](https://lobehub.com/mcp/lizhuofan-curry-henubci-mcp) · [维护者发布同步](docs/maintainers/RELEASE-SYNC.md)
- 支持 MCPB 0.4 和 `uv` 的客户端可在稳定版发布页下载同名 `.mcpb` 和 `.mcpb.sha256`，校验通过后导入。导入后请在客户端扩展目录（权限 `700`）运行 `uv run --locked --python 3.12 control_center.py` 完成本机登录；无法定位扩展目录时请改用稳定版 ZIP。

</details>

---

## 🤖 在 AI 客户端里可以这样问

| 场景 | 示例提问 |
| --- | --- |
| **安排工作** | 查本周课表和待交任务，找两个连续 60 分钟的空档。 |
| **布置与分配** | 核对我选的两位成员，让他们分别整理记录和复核，生成明天 18 点截止的任务预览。 |
| **提交成果** | 把我刚上传的附件和这段说明放入本轮提交预览，告诉我将提交第几版。 |
| **验收与完成** | 列出我能验收的最新成果，检查通过后是否会自动完成。 |
| **重新开启** | 先核对我能否重开任务，预览新一轮执行名单、分工和截止时间，告诉我会通知几人。 |
| **检索与跟进** | 搜索我指定的任务附件，标出来源和页码，再汇总本周提交与验收情况。 |
| **个人数据与小组** | 用本周进度起草工作记录，列出会改动的内容，等我核对。 |
| **课表与附件清理** | 列出我未关联的附件，先不要删除；导入课表时先说明现有课程会有哪些变化。 |

---

## 🗂️ 仓库结构

| 目录 / 文件 | 说明 |
| --- | --- |
| `server.py` · `service.py` · `connect.py` · `control_center.py` · `henubci.py` | 根目录核心入口：MCP 服务、业务查询核心、本机登录桥接、终端控制中心与 CLI |
| [henubci_mcp/](henubci_mcp/) | 核心 Python 包：`tasks/`（任务流）、`schedule/`（课表排期）、`attachments/`（附件与 OCR）、`runtime/`（分组/统计/更新）、`ui/`（桌面端） |
| [launchers/](launchers/README.md) | macOS / Linux 双击启动脚本（`安装`、`控制中心`、`登录`、`henubci`、`图形控制中心` 等），离线演示脚本归入 [launchers/demo/](launchers/demo/) |
| [tools/](tools/) | 本地辅助工具：`console.py`（终端调试）、`versions.py`（多版本切换）、`desktop.py` / `desktop_wheel.py` / `make_desktop.py`（桌面端辅助） |
| [examples/](examples/) | 离线模拟数据与实验原型：`demo.py`、`cases.py`、`task_demo.py`、`remote_lab.py`、`inline_demo.py`、`app_demo.py`、`antigravity_acp.py` |
| [docs/](docs/README.md) | 分类文档库：`getting-started/`、`clients/`、`workflows/`、`architecture/`、`maintainers/` |
| [mobile/](mobile/) | 手机浏览器只读服务（`/my-tasks`）与 Claude 手机端 OAuth 网关（`/ai/mcp`） |
| [adapters/dsh/](adapters/dsh/) · [skills/henubci/](skills/henubci/) | DSH 客户端适配器与源码内 Agent Skill |
| [macos/](macos/) · [packaging/mcpb/](packaging/mcpb/) · [scripts/release/](scripts/release/) | Apple Vision OCR 源码、MCPB 清单、发版与市场同步脚本 |
| [tests/](tests/) | 离线回归测试套件（全部使用模拟数据，不操作正式任务） |

### 本地开发与测试

```sh
uv sync --locked --python 3.12
.venv/bin/python -m unittest -v
.venv/bin/python tools/console.py --demo
.venv/bin/henubci --demo status        # 或 uv run henubci --demo status
.venv/bin/henubci-center --demo        # 或 uv run henubci-center --demo
```

---

## 📄 许可证

本项目使用 [Apache License 2.0](LICENSE)，署名见 [NOTICE](NOTICE)。第三方依赖遵循各自的许可证。

<!-- mcp-name: io.github.lizhuofan-curry/henubci-mcp -->
