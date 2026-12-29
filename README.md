<div align="center">

# HenuBCI MCP · v0.14.0-rc.2

**在 AI 客户端查课表、跟进任务、找共同空闲。**

[![Offline tests](https://github.com/lizhuofan-curry/HenuBCI-MCP/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/lizhuofan-curry/HenuBCI-MCP/actions/workflows/tests.yml)
[![GitHub Release](https://img.shields.io/github/v/release/lizhuofan-curry/HenuBCI-MCP?label=Release&color=156f61)](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/latest)
[![License Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-356dba)
![stdio](https://img.shields.io/badge/MCP-stdio-454b59)
[![MCP Badge](https://lobehub.com/badge/mcp/lizhuofan-curry-henubci-mcp?style=flat)](https://lobehub.com/mcp/lizhuofan-curry-henubci-mcp)

[最新稳定版](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/latest) · [文档总索引](docs/README.md) · [远程接入](docs/clients/CONNECT.md) · [对话 Skill](https://github.com/lizhuofan-curry/HenuBCI-MCP/blob/main/skills/henubci/SKILL.md) · [配套网站](https://github.com/lizhuofan-curry/lab-schedule)

</div>

> **版本兼容**　本候选版与稳定版 v0.13.0 均沿用 [lab-schedule](https://github.com/lizhuofan-curry/lab-schedule) 的 MCP Contract v1.0。新版连接诊断兼容未声明契约的旧站点，遇到其他主版本时提示核对并升级。该检查在 v0.13.0 标签发布后通过 [#31](https://github.com/lizhuofan-curry/HenuBCI-MCP/pull/31) 合入。
>
> **只读灰度**　新版远程查询仅向指定测试网络开放，首次连接需本人授权。远程任务写入和公开插件索引尚未开放。稳定版仍为 v0.13.0。请按[隔离接入检查表](docs/maintainers/DEV3-TRUSTED-STAGING.md)核对测试环境。

## 🧭 选择适合你的使用方式

| 使用方式 | 适用场景 | 是否需要本机安装 | 入口文档 |
| --- | --- | --- | --- |
| **远程免安装** | 站点已启用网关，可在 AI 客户端查课表、任务和共同空闲 | 无需本机 MCP 服务 | [AI 接入中心](docs/clients/CONNECT.md) · [部署检查表](docs/maintainers/REMOTE-DEPLOY.md) |
| **本机完整版（stdio）** | 日常本人查询、任务草稿预览、回执追踪、附件检索与对话核对 | 是（macOS / Linux，Python 3.11+） | [安装与排障](docs/getting-started/USAGE.md) · [多客户端接入](docs/clients/CLIENTS.md) |
| **离线模拟体验** | 无需账号，快速体验工具调用与提示模板 | 仅需 `uv` 或源码目录 | [一键体验与模板](docs/getting-started/GUIDES.md) · [LobeHub](https://lobehub.com/mcp/lizhuofan-curry-henubci-mcp) |
| **手机端 / Claude 手机端** | 浏览器直达 `/my-tasks` 或 Claude 手机端接入 `/ai/mcp` | 否（电脑可关机） | [手机浏览器](mobile/README.md) · [Claude 手机端](mobile/CLAUDE.md) |

### 工作原理与安全确认闭环

```mermaid
flowchart LR
    AI["AI 客户端<br/>(Codex / Claude / Cursor / DSH / Antigravity)"]

    subgraph Remote["远程模式（默认只读）"]
        GW["站点远程 MCP 网关<br/>(/connect/mcp)"]
    end

    subgraph Local["本机完整模式 (stdio)"]
        SRV["server.py<br/>(45 基础 / 82 任务工具)"]
        CC["控制中心 & 登录桥接<br/>(control_center.py / connect.py)"]
    end

    WEB["HenuBCI 网站<br/>(课表 / 任务 / 附件)"]
    USER["本人确认<br/>(网站 / 终端 / 对话授权)"]

    AI -- "HTTPS + OAuth / 令牌" --> GW --> WEB
    USER -. "单独授权后，在对话中确认新任务或公告" .-> AI
    AI -- "本机 stdio" --> SRV --> CC --> WEB
    SRV -. "1. 提交草稿预览 (10 分钟有效)" .-> WEB
    USER -- "2. 核对名单与正文后确认" --> WEB
    WEB -. "3. 返回 done 回执" .-> SRV
```

> **安全边界**：密码与 Cookie 仅由本机控制中心或网站浏览器处理，请勿贴到聊天或写进客户端配置。发布任务前须本人确认，结果以原操作回执 `done` 为准。

---

## 🌐 远程接入

先看网站的「AI 接入中心」。若显示暂未开放，请联系管理员核对[网关部署](docs/maintainers/REMOTE-DEPLOY.md)。

1. **选择客户端。** Codex 可在终端运行接入页的「复制命令」。已有同名连接请先核对地址，同址复用，异址停止。也可以展开对话方式，和反重力一样将接入指令发到有设置权限的新对话。若只复制了地址，请粘到客户端 MCP 设置的 URL 栏。详见[复制后粘到哪里](docs/clients/CONNECT.md#paste)。
2. **本人授权。** 在浏览器核对站点和账号，首次建议选「仅允许查询」。使用 DSH 插件时，按[凭据设置](docs/clients/CONNECT.md#dsh-凭据设置)保存个人访问令牌。
3. **问一句「今天有哪些课？」** 核对课程与教室。隔离测试站应返回模拟课表。还可试试[查临期任务和共同空闲](docs/clients/CONNECT.md#examples)。

**分享给成员**　实验室服务器启用[远程网关](docs/maintainers/REMOTE-DEPLOY.md)后，分享该站的 `/ai-connect` 页面。客户端用同一域名的 `/connect/mcp`。请勿转发本机测试地址或浏览器的授权回调链接。

**DSH 仅查询插件**支持从实验室 HTTPS 索引安装和切换固定提交。没有索引时可下载接入中心生成的本站 ZIP。两种方式只启用一种。[安装与重连](docs/clients/CONNECT.md#dsh-凭据设置) · [版本、索引与回退](docs/maintainers/DSH-MARKET.md)

### 💬 在对话中布置任务

远程连接默认只读。需要发布时，单独授权「对话布置」，有效期最长 15 分钟。仅支持新任务和可领取的公告。

1. 说出要求，例如「拟一条周五下午 5 点前整理会议记录的公告，限 2 人领取」。
2. 核对标题、内容、指定成员、限额、截止时间和通知人数。对当前摘要单独回复「确认」立即发布、「拒绝」作废或「暂缓」保留草稿。
3. 看到成功回执后再通知成员。若断线，请说「查刚才那笔操作的结果」，不要再次确认。暂缓或等待超时后，要先重新查看原草稿。

网站无法核验聊天原文，请只给可信客户端开放此权限。[权限范围与撤销方式](docs/clients/CONNECT.md#可用权限)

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
| **知识库只读** | 在终端运行 `.venv/bin/python connect.py`，输入 `LIBRARY` 后登录并保持窗口开启 | `server.py --profile library`（5 项独立工具） |
| **对话摘要与任务操作** | 统一登录后与查询共用连接 | `server.py --tasks --profile chat`（共 82 项，含回执查询） |

- 客户端 `command` 请填写安装目录下 `.venv/bin/python` 的绝对路径；**切勿**将密码或 Cookie 写入客户端配置。
- 可通过 `--profile` 组合 17 个场景（如 `--profile meeting,evidence`），或在支持刷新工具列表的客户端启用 `--dynamic`。详见 [客户端接入指南](docs/clients/CLIENTS.md) 与 [按需加载与场景分组](docs/clients/DISCOVERY.md)。

#### 只读查询个人和共享知识库

网站需支持 `POST /api/mcp/knowledge` 并启用 `MCP_CONNECT_ENABLED=1`。本机请先退出其他登录窗口。普通登录不会授权查询知识库，知识库分组单独使用，不与 `--tasks`、`--dynamic` 或 `--demo` 组合。

1. 先问“有哪些文档共享给我了？”也可以列出本人文档。每次返回至多 20 个名称和编号。
2. 选好文档后，可查 1–4 份材料中的关键词、向单份材料提问，或按选择顺序对比 2–4 份材料。例如“对比这两份方案的交通费，算出差额并附原文”。
3. 可以继续问“帮我复核这条引用”。服务会用文档编号、位置和摘录重新核对权限与原文。若站点未启用本地模型或答案无法核实，单文档问答只返回匹配片段和提示。

远程网关默认关闭此选项。部署相容的网关并设置 `HENUBCI_KNOWLEDGE_READ=1` 后，客户端需请求 `personal:read knowledge:read`，由本人选择“允许基础查询和知识库只读”。临时授权包含上述 5 项工具以及今日课表、任务摘要。原授权范围保持不变。

**隐私提示**　查询会向所选 AI 客户端提供文档名称、相关原文及位置。只连接可信客户端。此分组不能下载原件、修改文档、转共享或管理索引。撤销共享可阻止后续查询，已返回的内容可能仍在客户端的对话中。

### 3. 开启任务操作与本人确认

1. 运行 `./launchers/控制中心.command`，按 `1` 核对站点地址并登录，保持窗口开启。
2. **终端**：按 `t` 输入 `permissions`，或在另一终端运行 `./launchers/henubci.command --help`。**AI 客户端**：使用 `server.py --tasks --profile chat`（macOS 也可运行 `./launchers/Codex查询.command` 选 `2`）。
3. 预览草稿会发至网站（10 分钟内有效），由本人在确认渠道核对账号、名单、正文与通知范围后选择确认或拒绝；**只有回执为 `done` 才代表已执行**。
4. **对话内核对草稿（可选）**：网站启用后，统一登录时输入 `CHAT` 可授予本机 `--tasks --profile chat` 连接 15 分钟的布置授权，在对话中回复「确认 / 拒绝 / 暂缓」并核对原编号回执（详见 [任务操作与确认](docs/workflows/TASKS.md#对话执行) 与 [对话核对说明](docs/workflows/INLINE.md)）。

---

## 📦 离线模拟体验与 MCP 市场安装

安装 `uv` 后，无需账号即可用以下命令启动固定为 v0.11.0 的旧版模拟 stdio 服务。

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

以下示例面向本机完整版。远程接入请按[当前授权范围](docs/clients/CONNECT.md#可用权限)选择问题。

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
| [henubci_mcp/](henubci_mcp/) | 核心 Python 包含 `queries/`（查询）、`tasks/`（任务流）、`schedule/`（课表排期）、`attachments/`（附件与 OCR）、`runtime/`（分组/统计/更新）、`ui/`（桌面端） |
| [launchers/](launchers/README.md) | macOS / Linux 双击启动脚本（`安装`、`控制中心`、`登录`、`henubci`、`图形控制中心` 等），离线演示脚本归入 [launchers/demo/](launchers/demo/) |
| [tools/](tools/) | 本地辅助工具：`console.py`（终端调试）、`versions.py`（多版本切换）、`desktop.py` / `desktop_wheel.py` / `make_desktop.py`（桌面端辅助） |
| [examples/](examples/) | 离线模拟数据与实验原型：`demo.py`、`cases.py`、`task_demo.py`、`remote_lab.py`、`inline_demo.py`、`app_demo.py`、`antigravity_acp.py` |
| [docs/](docs/README.md) | 分类文档库：`getting-started/`、`clients/`、`workflows/`、`architecture/`、`maintainers/` |
| [mobile/](mobile/) | 手机网页（`/my-tasks`）、Claude 手机端（`/ai/mcp`）和通用 MCP 网关（`/connect/mcp`） |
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
