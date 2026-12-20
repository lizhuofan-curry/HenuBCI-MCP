<div align="center">

# HenuBCI MCP · v0.8.0

**在 AI 客户端或终端准备任务操作，由本人在网站逐项确认。**

[![Offline tests](https://github.com/lizhuofan-curry/HenuBCI-MCP/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/lizhuofan-curry/HenuBCI-MCP/actions/workflows/tests.yml)
[![GitHub Release](https://img.shields.io/github/v/release/lizhuofan-curry/HenuBCI-MCP?label=Release&color=156f61)](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/latest)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-356dba)
![stdio](https://img.shields.io/badge/MCP-stdio-454b59)

[📦 下载 v0.8.0 源码包](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/download/v0.8.0/HenuBCI-MCP-v0.8.0.zip) · [SHA-256 校验文件](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/download/v0.8.0/HenuBCI-MCP-v0.8.0.zip.sha256) · [发布说明](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/tag/v0.8.0)

</div>

**macOS / Linux · Python 3.11+ · 本机 stdio**　默认 43 项基础工具，任务模式共 54 项。

## 一键模拟体验

[在 LobeHub 选择 Python 安装](https://lobehub.com/mcp/lizhuofan-curry-henubci-mcp) · [5 个提示模板与 4 份参考资料](docs/GUIDES.md)

安装 uv 后，客户端可直接用以下命令启动模拟 stdio 服务。首次联网下载，不需要账号。真实数据仍需下方的独立目录与本人登录。

```sh
uvx --isolated --python 3.12 --from henubci-mcp@https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/download/v0.8.0/HenuBCI-MCP-v0.8.0.zip henubci-mcp --demo
```

## 🤖 在 AI 客户端里使用

| 想做什么 | 可以这样说 |
| --- | --- |
| 安排工作 | 查本周课表和待交任务，找两个连续 60 分钟的空档。 |
| 布置与分配 | 核对我选的两位成员，让他们分别整理记录和复核，生成明天 18 点截止的任务预览。 |
| 提交成果 | 把我刚上传的附件和这段说明放入本轮提交预览，告诉我将提交第几版。 |
| 验收与完成 | 列出我能验收的最新成果，检查通过后是否会自动完成。 |
| 重新开启 | 先核对我能否重开任务，预览新一轮执行名单、分工和截止时间，告诉我会通知几人。 |
| 跟进变化 | 搜索我指定的任务附件，标出来源和页码，再汇总本周提交与验收情况。 |

**🔄 从 v0.7.0 升级**　将客户端和登录程序一起切到新目录。使用工具白名单时加入 `prepare_reopen_task`。站点需支持 `canReopen`。重开保留原轮历史，由本人确认后开启新一轮。[查看重开步骤和支持范围](docs/TASKS.md#reopen)

## 🚀 第一次使用

下载上方 ZIP 和校验文件，安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)。macOS 在下载目录执行以下命令，Linux 将第一行的 `shasum -a 256` 换成 `sha256sum`。校验成功后再解压到新目录。

```sh
shasum -a 256 -c HenuBCI-MCP-v0.8.0.zip.sha256
unzip HenuBCI-MCP-v0.8.0.zip
cd HenuBCI-MCP-v0.8.0
chmod 700 .
uv sync --locked --python 3.12
.venv/bin/python control_center.py --demo
```

无需账号即可体验模拟查询。按 `b` 看简报，`w` 看周报，`8` 查单项工具。**从 v0.6.0 升级请手动下载**，旧版更新器不识别新版分目录结构。保留旧目录和客户端配置，详见[升级与回退](docs/USAGE.md#upgrade)。

## 📝 开启任务操作

1. 确认站点已支持任务预览。在项目目录运行 `./控制中心.command --tasks`，按 `1` 核对地址并登录，保持窗口开启。
2. **终端**按 `t` 输入 `permissions`，或在另一终端运行 `./henubci.command --help`。**AI 客户端**用同一目录的 Python 启动 `server.py --tasks`，也可在 Mac 运行 `./Codex查询.command` 选 `3`。
3. 查看预览后，本人在独立浏览器会话核对账号、名单、正文、版本及通知范围，选择确认或拒绝。只有回执为 `done` 才表示已执行。

> 预览会将草稿发送至网站，10 分钟内有效。附件由本人在浏览器选取并上传。禁止把凭据交给 AI 或让 AI 代为确认。普通登录与模拟模式不会启用任务操作。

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
