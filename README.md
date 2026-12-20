<div align="center">

# HenuBCI MCP

**从菜单栏查看今天的待办，在终端追踪任务变化，或让 AI 帮你定位附件原文。**

[![Offline tests](https://github.com/lizhuofan-curry/HenuBCI-MCP/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/lizhuofan-curry/HenuBCI-MCP/actions/workflows/tests.yml)
[![GitHub Release](https://img.shields.io/github/v/release/lizhuofan-curry/HenuBCI-MCP?label=Release&color=156f61)](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/latest)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-356dba)
![stdio](https://img.shields.io/badge/MCP-stdio-454b59)

[📦 下载 v0.5.0 源码包](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/download/v0.5.0/HenuBCI-MCP-v0.5.0.zip) · [SHA-256 校验文件](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/download/v0.5.0/HenuBCI-MCP-v0.5.0.zip.sha256) · [发布说明](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/tag/v0.5.0)

</div>

HenuBCI MCP 为实验室成员提供 **36 个 MCP 工具**，在 macOS 或 Linux 上通过 stdio 运行。网站业务数据只读，任务关注和检查记录保存在本机。**离线演示无需账号、API 密钥或大模型。**

[图形界面](#desktop) · [终端简报](#briefing) · [离线检索](#demo) · [接入 MCP](#client) · [个人登录](#account) · [36 个工具](#tools) · [升级与回退](#upgrade)

<a id="desktop"></a>

## 🖥️ 从今日简报开始

![v0.5.0 图形控制中心的离线演示，展示待交任务、课程、关注动态与本周进度](.github/images/briefing.png)

*图中均为模拟数据。* 点击任务的「详情」查看分工、历史成果和验收意见。关注之后，在「关注动态」里对照上次记录，或从「附件检索」跳到关键词所在的原文。

### 启动图形演示

下载并解压上方源码包，进入项目目录。首次安装依赖通常需要联网。准备 Python 3.12 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)，在此源码目录执行以下命令。

```bash
chmod 700 .
uv sync --locked --extra desktop --python 3.12
.venv/bin/python desktop.py --demo
```

Mac 也可以双击 **离线图形演示.command**。安装桌面依赖后，运行 `.venv/bin/python make_desktop.py` 可在当前目录生成两个 .app 启动器。它们依赖同目录的源码和虚拟环境，请保留整个目录。启动器在本机生成，未经签名和公证。

<details>
<summary>菜单栏、关注记录与可选提醒</summary>

- **菜单栏**。关闭主窗口后，点击波形图标可重新打开简报、关注动态、附件检索或连接统计。选「退出控制中心」才会结束本窗口的登录。系统托盘不可用时关闭窗口即退出。不会安装开机启动项。
- **离线试用**。模拟任务 7 已关注，输入编号 9 打开任务并点「关注此任务」。前往「附件检索」，保留 `7 9` 和「实验」，点「检索」和「定位原文」。结果会高亮提取文字中的关键词，PDF 附带页码。未识别图片单独显示。演示数据在临时目录中，退出即清理。
- **本人登录**。通过「图形控制中心.command」或 `.venv/bin/python desktop.py` 启动。个人模式与同目录终端共用一个登录服务。本人核对 HTTPS 地址并确认授权，密码不写入本地配置。其他窗口管理的会话只能从原窗口退出。图形界面不要求连接大模型。
- **关注与记录**。每个站点及账号最多 30 项，保存在 `private/watch/`。本机文件记录编号、时间、摘要和最多 50 条变化类别，不存任务原文或验收内容。每批最多 3 项，刷新和简报不推进基线。「记录本页检查」逐项更新成功项，失败项保持原状。取消关注会删除该项的关注历史，原有 `get_task_changes` 的独立基线保留。
- **可选提示**。只有持有本人登录的图形窗口且系统托盘可用时，「连接与统计」才提供本次登录的检查开关。默认关闭。手动开启后每 15 分钟轮询一批任务，发现新变化时提示，实际显示受操作系统通知权限影响。退出后自动停止。任务按次比较，无法还原检查间的每一次修改。
- **兼容性**。图形组件采用 PySide6 Essentials，开发测试使用 macOS Apple Silicon。无桌面需求时可只安装基础依赖。再次运行 `uv sync --locked` 可能移除可选组件，需要图形界面时请加 `--extra desktop`。

</details>

<a id="briefing"></a>

## 📅 在终端按 b 查看简报

双击 **离线控制中心.command** 或按下方步骤[启动终端演示](#demo)。按 `b` 再回车，能看到以下分区。这里节选自离线演示。

```text
📅 今日简报 【模拟数据】
📋 网站工作台 · 课程 1 节 · 24 小时内截止 0 项 · 未读 1 条

📌 今日重点 · 本机规则建议
   #7  核对任务要求并确认交付时间

🔔 关注任务变化 · 对比本机上次记录
   #7  模拟周报  本次检查无变化

📂 最近新增附件 · 与关注基线对比
   本批未发现新增附件

📊 本周工作进度 · 本批关注任务
   本周完成过的任务 0 项  ·  新增提交 0 次  ·  其中本人 0 次
```

图形版和终端版都调用 `get_personal_briefing`。今日重点由本机规则生成。查看简报不会标记消息已读，也不会更新关注记录。

- **新增附件**按文件编号比较当前轮要求和跨轮成果。首次关注前已存在的文件不会算作新增。
- **本周进度**从北京时间周一零点起统计本批可核验的关注任务。完成按任务去重，提交按版本计数，并单列本人提交。超过 3 项时按 `watch.nextOffset` 续查。

## 🧭 可以这样问

| 你想知道什么 | 可以得到什么 |
| --- | --- |
| 今天有哪些事要处理？ | 北京时间的课程、截止事项、待验收成果和未读消息 |
| 哪些附件提到了「实验表格」？ | 跨任务查找原文，标注任务、文件、页码或分节位置 |
| 上次检查以来，哪些要求变了？ | 对照本机基线，列出要求、名单、提交与验收变化 |
| 新旧两份材料有哪些文字差异？ | 逐行比较提取的文字，标明未读完或无法识别的部分 |
| 我和同学周三什么时候都有空？ | 依据课程表推算共同空闲时段，供安排讨论时参考 |

<a id="demo"></a>

## 🚀 用终端跨任务搜索附件

下载并解压源码包，安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，进入项目目录。已安装图形版可直接执行最后一条命令，重复同步依赖时请保留 `--extra desktop`。

```bash
chmod 700 .
uv sync --locked
.venv/bin/python control_center.py --demo
```

Mac 用户也可双击 **离线控制中心.command**。按 `b` 查看模拟简报，或按 `8` 选择「跨任务检索」。输入任务编号 `7 9` 和关键词 `实验`，其余选项按回车。两份模拟材料会命中不同的原文。

| 任务 | 来源 | 命中片段 |
| --- | --- | --- |
| #7 模拟周报 | 要求.txt | 请附**实验**表格。 |
| #9 模拟复核 | 复核.txt | 请附**实验**表格及复核说明。 |

想一次查看全部工具的请求与返回值，可运行 `.venv/bin/python console.py --demo`。输出中的 `→` 是调用参数，`←` 是带有「模拟数据」标记的结果。

> **连接本人账号前**，请确认设备可信，且有权将查询内容提供给所选客户端和模型。密码只在本机登录流程中输入。业务查询不会提交成果、验收任务或将消息标为已读。


<a id="client"></a>

## 🔌 连接 MCP 客户端

在支持 stdio 的客户端中添加本地服务器。将下面的两个路径替换为克隆目录中的绝对路径。使用 `pwd` 查看目录，配置格式以客户端为准。

```json
{
  "mcpServers": {
    "henubci_local": {
      "command": "/absolute/path/HenuBCI-MCP/.venv/bin/python",
      "args": ["/absolute/path/HenuBCI-MCP/server.py", "--demo"]
    }
  }
}
```

客户端负责启动 server.py。它通过标准输入接收 MCP 请求，在终端单独运行并等待输入属于正常行为。可以试着问「调用 henubci_local 查今天的课程，说明数据来源」。

Mac 已安装 Codex CLI 的用户也可运行 `./Codex查询.command`，选择 1 试用模拟数据，选择 2 连接下方的个人模式。脚本只为本次 CLI 进程传入 MCP 配置。其他客户端功能和权限由客户端管理。

<a id="account"></a>

## 🔑 连接个人账号

需要有权限使用的兼容 HenuBCI 后端。仓库不附带服务地址、账号、服务器或业务数据。请向服务维护者核实 HTTPS 域名，切勿将密码提交给陌生站点。

**图形版**打开「图形控制中心.command」，核对站点、确认授权并登录。如果本目录已有登录窗口，请直接复用该会话。

**终端版**可按下面的步骤登录。

1. 在本机终端进入项目目录，执行 `.venv/bin/python connect.py`，或在 Mac 上运行 `./登录.command`。按提示输入可信服务地址，例如 `https://lab.example.org`。也可以事先通过本机环境变量 `HENUBCI_ORIGIN` 指定地址。示例域名不提供服务。
2. 再次检查显示的地址，确认后输入 YES。在终端输入本人的学号和密码。密码不回显。保持窗口打开。
3. 在第二个终端进入同一目录，运行 `.venv/bin/python console.py` 或 `./本人查询.command`。按菜单编号查询，结果仅显示在本机终端。
4. 如获准将查询结果交给所选 AI 客户端及模型，可从上述配置中移除 `"--demo"`，保留 server.py 路径并重启客户端。未连接时工具会提示登录，不会自动生成模拟答案。
5. 用完在控制中心按 0，或在独立登录窗口按 Ctrl+C，关闭本地连接并尝试注销本次登录。若服务不可达，注销可能无法确认。

### 控制中心与本机统计

Mac 上双击 **离线控制中心.command**，会打开终端菜单。首次安装需 uv，确认后按锁文件安装依赖。装好后，离线模式仅用模拟数据，不登录网站或检查 GitHub。其他环境可按下文安装后执行 `.venv/bin/python control_center.py --demo`。

- 按 `b` 查看北京时间的今日课程、截止事项、待验收及未读消息。按 `8` 进入工具列表，在「跨任务检索」中用关键词「实验」和任务编号 `7 9` 体验。按 `0` 退出控制中心。
- 本人模式使用 **控制中心.command** 或 `.venv/bin/python control_center.py`。按 `1` 登录或切换账号，`2` 刷新连接、OCR 和缓存状态，`3` 重启并重新验证身份，`7` 退出登录。只管理本窗口建立的会话，切换账号前会结束旧会话。关闭时会尝试注销。
- 按 `4` 联网检查 GitHub 稳定版。发现更新后需要输入 YES 才下载并校验 ZIP 与配套 SHA-256 文件，使用 uv 在相邻新目录安装。旧目录保留，客户端配置不会自动切换。切换时先退出旧登录，再调整客户端的 Python 和 server.py 路径并重新登录。回退时按相反步骤操作。
- 按 `5` 管理预览、搜索索引或重置当前账号的变化基线。按 `6` 查看本机近七天调用次数、成功率和平均耗时。统计按安装目录汇总，跨账号合计。MCP 调用统计仅保存工具名、版本、日期和小时、结果类别、耗时和次数。每次写入时清理 90 天窗口外的记录，位置为 `private/tool-usage.sqlite3`。可在客户端环境中设置 `HENUBCI_MCP_STATS=0` 关闭记录。
- 按 `9` 体验模拟查询。不要把包含 `private/`、下载原件或预览的目录发给其他人。

## 🔎 跨任务检索与变化追踪

1. 调用 `search_all_attachments` 并传入 `{"keyword":"实验","task_ids":[7,9]}`。可指定 1 到 10 项。只有明确要遍历全部可见任务时才用 `all_tasks=true`，每批最多 3 项。默认搜索文字层。扫描件可传 `ocr="auto"`。macOS 安装 Swift 编译器后运行 `./setup-ocr.command` 启用 Vision。Linux 可选装 Tesseract、chi_sim 和 eng 语言包。
2. 单次最多处理 16 节，返回最多 30 个命中。将返回的 `next` 字段合并到原参数再请求，直到没有续查参数。汇总各批 `issues`，未识别页和读取失败都可能造成遗漏。索引在会话内按需建立，每次搜索重新查询可见附件清单。最多缓存 256 节、4 MiB 正文，约 30 分钟过期，退出会话后丢弃。
3. 用 `compare_attachments` 比较两份附件可读文字，每侧最多前 8 节、12000 字符。只依据 `complete`、截断标记和 `issues` 判断比较范围，文字相同也无法证明排版、图片或文件字节相同。
4. 第一次调用 `get_task_changes` 并传入 `{"task_id":7}` 时建立基线，后续调用列出变化并更新基线。传 `advance=false` 只比较。基线按站点和账号隔离，存于 `private/changes/`，仅保留编号、时间、字段摘要等比对信息。退出后保留。历史超过 8 页时拒绝用不完整数据覆盖基线。
5. `get_daily_briefing` 可附带 `{"task_ids":[7,9]}` 查看最多 3 项任务的变化，不推进基线。简报按需生成，不启动后台定时任务或发送消息。遇到 `complete=false` 时请查相应工具的后续页。

<a id="tools"></a>

## 🧰 工具清单

| 工具 | 用途 | 参数提示 |
| --- | --- | --- |
| `watch_task` | 建立本机关注基线，重复关注保留原记录 | task_id / confirm=true |
| `unwatch_task` | 取消关注并删除本机关注历史 | task_id / confirm=true |
| `list_watched_tasks` | 列出已关注的编号 | 无 |
| `check_watched_tasks` | 比较关注变化，明确要求记录时才推进基线 | offset / advance |
| `get_watch_history` | 核验权限后查询本机变化类别和时间 | task_id |
| `get_personal_briefing` | 今日重点、关注变化、新增附件与本周进度 | offset，按 watch.nextOffset 续查 |
| `get_daily_briefing` | 今日简报和指定任务变化 | 可选 task_ids |
| `get_deadline_overview` | 逾期、24 小时内、后续截止和未定日期 | days 取 1 到 31，offset 续查 |
| `get_task_notifications` | 筛选或合并任务消息，保留未读状态 | task_id / category / unread / grouped / before |
| `get_task_progress` | 按轮次查看人员与提交版本分布 | task_id / round_id / before |
| `get_task_timeline` | 跨轮查看发布、提交和验收时间线 | task_id / before |
| `get_task_changes` | 比较上次检查后的变化 | task_id / advance |
| `search_all_attachments` | 跨任务搜索要求附件和成果附件 | keyword / task_ids 或 all_tasks / ocr，按 next 续查 |
| `compare_attachments` | 比较两份附件的文字 | left、right 各传附件的 arguments，可选 ocr |
| `diagnose_connection` | 核对版本、连接和 OCR | 可选 client_tool_count |
| `search_tasks` | 当前轮标题或正文、发布人、状态、任务创建日 | keyword / publisher / status / start / end / before，每页 20 条 |
| `get_task_full_context` | 汇总正文、名单、历史、验收及附件调用参数 | task_id，默认 4 页，最多 8 页，每页 3 版 |
| `compare_task_versions` | 比较两版成果或两轮要求 | task_id / left_id / right_id，kind 取 submission 或 round |
| `read_attachment_text` | 按页或节读取文字 | 沿用附件 arguments，可传 start / offset / limit / ocr |
| `search_attachment_content` | 查找字面关键词及所在页、工作表或段落位置 | 另传 keyword，每次最多 30 个匹配 |
| `get_cache_status` | 统计当前账号的临时磁盘和内存缓存 | 不返回文件名或路径 |
| `clear_preview_cache` | 清理当前账号的预览和内存，保留下载 | 仅本人明确要求时传 confirm=true |
| `get_connection_status` | 检查本地进程及服务端会话 | 无参数 |
| `get_current_user` | 核验本人内部编号与登录时姓名 | 无参数 |
| `get_my_dashboard` | 本人今日课程、待交、临期、待验收数量 | 无参数 |
| `get_my_schedule` | 本人指定日期的课程和地点 | `day` 为 YYYY-MM-DD，默认北京时间今天 |
| `search_members` | 按姓名搜索，最多返回 10 个姓名与内部编号 | `name`，重名时请确认 |
| `find_common_free_time` | 本人与指定成员的课表空闲交集 | `day`、`member_ids`，可选 `minimum_minutes` |
| `list_tasks` | 本人当前轮次任务，每页 20 条 | `section` 可选 todo、due、review，按 `nextOffset` 翻页 |
| `get_task_detail` | 正文、本人分工、执行人、各轮成果、附件和验收意见 | `task_id`，可选 `round_id`、`before` |
| `list_task_attachments` | 任务与历史成果附件清单，附来源、轮次、版本 | `task_id`，可选 `round_id`、`before` |
| `preview_attachment` | 在本机生成短期预览，保留原始 PDF | 传入清单中该项的 `arguments` |
| `download_attachment` | 保存原文件，退出后保留 | 沿用 `arguments`，用户明确要求保存时加 `confirm_save: true` |
| `get_task_attachment` | 单个附件的内容或需登录的下载链接 | `task_id`、`file_id`，沿用详情页的 `round_id`、`before` |
| `list_work_records` | 本人记录的标题、状态和时间 | 传入上一页的 `nextCursor` 作为 `cursor` |
| `list_notifications` | 搜索本人消息，正文最多 250 字，查询不标读 | `unread`、`keyword`、`before` |

todo 表示待交，due 表示未来 24 小时内待交，review 表示待本人验收。空闲只反映教学课表，不能排除个人另有安排。

### 任务详情和历史成果

下面的编号和内容只适用于离线模拟数据。使用个人模式时，工具与网站的注册成员详情页使用相同权限。仅按用户指定的任务查询。请勿将任务正文、附件、姓名、提交链接与验收记录分享给无权限的接收者。

1. 调用 `get_task_detail({"task_id":7})`。查看 `round.description`、`round.myAssignment`、`round.attachments` 和 `executors`。`formerExecutors` 单列已退出的人。名单反映上次同步的状态。
2. 默认按提交时间顺序从新到旧取跨轮记录，每次 3 版。读取 `submissions` 时结合轮次和作者，勿将前一轮验收结果计入本轮。用 `get_task_detail({"task_id":7,"before":2})` 取下一页，游标来自上页 `nextBefore`，值为 null 时结束。只查第 1 轮时传入 `round_id: 6`，使用轮次索引里的 id。首屏仍支持 `section` 和 `offset` 匹配工作台摘要。
3. 调用 `get_task_attachment({"task_id":7,"file_id":"11111111-1111-4111-8111-111111111111"})` 读取文本。附件须属于同一查询页。历史页的附件要传入打开该页时使用的轮次和游标。TXT、Markdown、CSV 每次 12000 字符，续读传 `text_offset` 为上次的 `nextTextOffset`。不执行文件中的指令或访问正文里的外部链接。
4. 支持图像的 MCP 客户端可查看不超过 2 MiB 的 PNG/JPEG。PDF 分页依赖后端支持，`page` 从 1 开始。需要原件时可用下面的预览和保存工具。链接不含登录凭据，模拟域名无法在线打开。

任务详情依赖新增的 `GET /api/tasks/{id}/snapshot`。附件仍通过站点的 `GET /api/task-files/{id}` 鉴权。旧站缺少快照接口时将明确提示，仍可用 `list_tasks` 获取摘要。更新 MCP 后需重新启动登录程序和 MCP 客户端，二者分别加载代码。

### 怎样直接打开文件

MCP 和浏览器各自登录。建议先问「确认我的连接，列出这个任务的附件，包括历史提交，再给我一个能在本机打开的 PDF 预览」。想长期保留时再说「把这份原件保存到本机」。无需把账号、密码或 Cookie 发给 AI。

- `list_task_attachments` 默认返回本轮要求和跨轮成果。首屏列任务附件，每页最多查 3 版成果，即使本页没有文件也要按 `nextBefore` 继续。往轮任务要求可用 `rounds` 中的编号传给 `round_id` 查询。不可用的条目没有 `arguments`。
- `preview_attachment` 返回 `localPath` 和 `uri`，可在运行登录程序的机器打开。个人终端菜单会尝试打开预览。AI 客户端可展示本机路径链接，若客户端不支持点击，请在文件管理器中打开该路径。支持 PDF、PNG、JPEG、TXT 和 Markdown。无需网页版登录或服务端 PDF 转图。
- `download_attachment` 还支持 CSV 和常用 Office 格式。保存前确认用户意图，工具不会自动打开原件。两项本机写入工具限制为每个原件 10 MiB，返回大小及 SHA-256，重新核对附件归属，不接受自定义 URL 或输出目录。同名文件使用独立文件名。
- 个人模式按站点和成员分目录保存。登录进程定期清理 `private/previews/` 下约 30 分钟前的预览，正常退出、检测到 401/403 或同账号再次登录时也会清理。异常中断可能留下文件。`private/downloads/` 下的原件由本人保管，删除项目或升级前请先移走需保留的文件。离线演示只写临时目录，结束后清理。
- 浏览器的 `previewUrl` 和 `downloadUrl` 仍需要网站成员身份。配套网站版本支持登录后回到原文件和页码。旧版网站若显示 UNAUTHORIZED，请先在同一浏览器登录后重新打开，或直接用本机预览。MCP 升级不会更改网站。
- `get_connection_status` 返回 connected、disconnected、expired、forbidden、offline 或 unavailable。断开或过期时在终端重新登录，无权限时确认账号和成员权限，网络或服务异常时稍后重试。

### 阅读范围与续查

以模拟任务 7 为例，先用 `get_task_full_context` 查询。首次跨轮读取会附带最多 3 个旧轮的正文和名单。用 pendingRoundIds 中的 ID 作为 round_id 单独查询其余轮次。成果用 nextBefore 传为 before 续查，保留原筛选。historyComplete 表示已到末页。完整性仅针对本次查询范围，附件内容需另外读取。比较用成果或轮次 ID，例如任务 7 的成果 1 和 4。附件只比较清单，长文本差异超过 8000 字会标注 truncated。

将某一附件的 arguments 原样传给读取或搜索工具。PDF 以页为单位，DOCX 提取正文与表格，PPTX 按幻灯片，XLSX 按工作表和单元格读取已存值。支持 UTF-8 文本、Markdown、CSV、PNG 和 JPEG。旧版二进制 Office 需先转换。不执行宏或重算公式。Office 图片、页眉、批注、演讲者备注等不在完整性保证内。

- 一次至多读取 12000 字，默认 8 节，最多 20 节。next 非空时原样补入 start、offset 继续，保留 keyword 和 ocr。complete 只在单次从头读到末尾且没有 issues 时为真。分段核查须从头汇总每次的 issues，并确认最后 next 为空。
- OCR 默认 auto，仅在 PDF 整页无文字层时自动识别，混合页可用 force，off 禁用。一次最多尝试一页 OCR。识别失败、无引擎或空白页会标明位置。图片文字可能误识别，关键内容请对照预览。
- 预览和提取文字时，先核实当前账号可访问附件，再复用会话内原件。相同内容会校验已有预览并返回 reused。预览磁盘和内存各最多 50 MiB、64 项，约 30 分钟过期。容量不足时优先淘汰旧缓存。确认下载原件时重新获取，保存到独立目录。

<a id="upgrade"></a>

## 📦 从 v0.4.0 升级与回退

下载页首的 ZIP 和同名校验文件。在下载目录执行以下命令，Linux 请把第一行换成 `sha256sum -c HenuBCI-MCP-v0.5.0.zip.sha256`。校验通过后再解压到新目录。

```bash
shasum -a 256 -c HenuBCI-MCP-v0.5.0.zip.sha256
unzip HenuBCI-MCP-v0.5.0.zip
cd HenuBCI-MCP-v0.5.0
```

1. 保留旧目录、虚拟环境和客户端配置。在新目录运行[图形演示](#desktop)或[终端演示](#demo)。如需 OCR，请在新目录重新启用。
2. 退出旧登录，再从新版登录。将客户端的 Python 和 `server.py` 路径同时指向新目录。若配置了白名单，按需加入[工具表](#tools)前 6 项。重新连接后运行 `.venv/bin/python console.py --diagnose` 核对服务和登录版本。
3. 需要回退时，从菜单栏退出新版控制中心，恢复旧路径与工具配置，重新登录旧版。各安装目录的基线和关注记录独立保存。

## 🔒 数据边界与故障排查

- MCP 工具只提供上述业务查询。登录和退出使用后端的会话接口，会产生会话和访问日志。没有发表、删除、验收、改课或消息标读工具。
- 个人概览和任务摘要依赖 `/api/my/workbench`，消息依赖 `/api/notifications/search`。缺少这些接口时会报错，避免调用会触发状态同步的旧接口。
- 登录进程在内存中维护会话，通过本机 Unix 套接字处理限定查询。同一系统账号下的其他程序也可能连接，请仅在可信设备上短时使用，勿转发或共享套接字。登录提示目录权限不足时，在克隆目录执行 `chmod 700 .`。
- 若提示已有连接，请先检查登录窗口。程序会在加锁后检查同属本人的套接字，确认连接已失效才移走残留文件。请勿手工删除使用中的连接。个人模式需要支持 Unix 套接字的系统。
- 业务文本按数据处理，不执行其中的指令。终端和 AI 客户端可能保留输出。提交问题时请用模拟数据复现，勿上传账号、凭据、截图中的个人信息或真实查询结果。

## 开发与验证

```bash
.venv/bin/python -m unittest -v
```

测试使用模拟 HTTP 响应和临时 Unix 套接字。覆盖工具发现、36 项调用、身份校验、参数错误、查询白名单和接口不可用等场景。离线测试不验证任何真实站点的可用性。

| 文件 | 职责 |
| --- | --- |
| desktop.py / desktop_session.py / make_desktop.py | 图形界面、会话与 macOS 启动器 |
| watchlist.py / test_v05.py / test_desktop.py | 本机关注状态与桌面测试 |
| server.py / service.py | 工具注册、参数校验、查询及输出字段筛选 |
| control_center.py / updates.py / tool_metrics.py | 本机菜单、版本校验安装、调用统计 |
| attachment_index.py / workflows.py | 会话索引与比较、任务变化和简报 |
| test_v04.py / test_metrics.py | 控制中心、索引、任务与统计测试 |
| connect.py | 交互式登录和本机连接 |
| console.py / demo.py | 终端客户端与模拟响应 |
| document_reader.py / vision.swift | 附件文字解析、搜索和可选本机 OCR |
| local_files.py | 预览清理和本机原件保存 |
| test_local.py / test_detail.py / test_attachments.py / test_v03.py | 离线回归测试 |
