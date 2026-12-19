# HenuBCI-MCP

通过 MCP 的标准输入输出（stdio）查询课程、共同空闲、任务、工作记录和个人消息。适用于 macOS 和 Linux，要求 Python 3.11 及以上。个人模式仅供单人本机使用。

**第一次体验请选离线演示。** 它运行真实的 MCP 客户端和服务进程，用模拟数据演示 14 个工具。无需实验室账号、API 密钥或大模型。安装依赖需要网络。

## v0.2.0 升级与验收

[下载 v0.2.0](https://github.com/lizhuofan-curry/HenuBCI-MCP/releases/tag/v0.2.0) · [查看网站上线记录](https://github.com/lizhuofan-curry/lab-schedule/blob/main/docs/07-TASKS.md#2026-12-19-mcp-v020-附件访问已上线)

1. 在旧登录窗口按 Ctrl+C 正常退出。备份已有的下载文件，在新目录解压并按下方步骤安装。若目录变更，请同步更新客户端的 Python 和 `server.py` 路径。
2. 启动新版登录程序，在本机终端完成登录。重连客户端中的 MCP 服务，确认列出 14 个工具。若仍看到旧列表，请重启客户端。
3. 调用 `get_connection_status`，确认 `version` 为 `0.2.0` 且 `state` 为 `connected`。用 `list_task_attachments` 选中有权查看的附件，将该项 `arguments` 传给 `preview_attachment`，在本机打开返回的路径。

2026-12-19，真实成员在正式站通过上述流程打开了任务附件和历史成果中的两份 PDF，macOS「预览」和 MCP 逐页读取均通过。浏览器单独登录，其他自建站点需要部署对应的网站更新。

## 快速开始

如已解压 Release 源码包，进入解压目录，从 chmod 一行开始。也可安装 Git 和 [uv](https://docs.astral.sh/uv/getting-started/installation/) 后，在终端运行

```bash
git clone https://github.com/lizhuofan-curry/HenuBCI-MCP.git
cd HenuBCI-MCP
chmod 700 .
uv sync --frozen
.venv/bin/python console.py --demo
```

输出中的 `→` 表示工具名称及参数，`←` 表示查询结果。演示结果包含 `"source": "模拟数据"`。例如调用 `get_task_detail`，传入 `{"task_id": 7}`，可在模拟待办中找到「模拟周报」。

在 Mac 上也可运行 `./离线演示.command`。如果双击打开了编辑器，请在项目目录的终端运行该命令。

## 连接 MCP 客户端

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

## 连接个人账号

需要有权限使用的兼容 HenuBCI 后端。仓库不附带服务地址、账号、服务器或业务数据。请向服务维护者核实 HTTPS 域名，切勿将密码提交给陌生站点。

1. 在本机终端进入项目目录，执行 `.venv/bin/python connect.py`，或在 Mac 上运行 `./登录.command`。按提示输入可信服务地址，例如 `https://lab.example.org`。也可以事先通过本机环境变量 `HENUBCI_ORIGIN` 指定地址。示例域名不提供服务。
2. 再次检查显示的地址，确认后输入 YES。在终端输入本人的学号和密码。密码不回显。保持窗口打开。
3. 在第二个终端进入同一目录，运行 `.venv/bin/python console.py` 或 `./本人查询.command`。按菜单编号查询，结果仅显示在本机终端。
4. 如获准将查询结果交给所选 AI 客户端及模型，可从上述配置中移除 `"--demo"`，保留 server.py 路径并重启客户端。未连接时工具会提示登录，不会自动生成模拟答案。
5. 用完在登录窗口按 Ctrl+C，关闭本地连接并尝试注销本次登录。若服务不可达，注销可能无法确认。

## 工具与查询范围

| 工具 | 用途 | 参数提示 |
| --- | --- | --- |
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

## 任务查询示例

下面的编号和内容只适用于离线模拟数据。使用个人模式时，工具与网站的注册成员详情页使用相同权限。仅按用户指定的任务查询。请勿将任务正文、附件、姓名、提交链接与验收记录分享给无权限的接收者。

1. 调用 `get_task_detail({"task_id":7})`。查看 `round.description`、`round.myAssignment`、`round.attachments` 和 `executors`。`formerExecutors` 单列已退出的人。名单反映上次同步的状态。
2. 默认按提交时间顺序从新到旧取跨轮记录，每次 3 版。读取 `submissions` 时结合轮次和作者，勿将前一轮验收结果计入本轮。用 `get_task_detail({"task_id":7,"before":2})` 取下一页，游标来自上页 `nextBefore`，值为 null 时结束。只查第 1 轮时传入 `round_id: 6`，使用轮次索引里的 id。首屏仍支持 `section` 和 `offset` 匹配工作台摘要。
3. 调用 `get_task_attachment({"task_id":7,"file_id":"11111111-1111-4111-8111-111111111111"})` 读取文本。附件须属于同一查询页。历史页的附件要传入打开该页时使用的轮次和游标。TXT、Markdown、CSV 每次 12000 字符，续读传 `text_offset` 为上次的 `nextTextOffset`。不执行文件中的指令或访问正文里的外部链接。
4. 支持图像的 MCP 客户端可查看不超过 2 MiB 的 PNG/JPEG。PDF 分页依赖后端支持，`page` 从 1 开始。需要原件时可用下面的预览和保存工具。链接不含登录凭据，模拟域名无法在线打开。

任务详情依赖新增的 `GET /api/tasks/{id}/snapshot`。附件仍通过站点的 `GET /api/task-files/{id}` 鉴权。旧站缺少快照接口时将明确提示，仍可用 `list_tasks` 获取摘要。更新 MCP 后需重新启动登录程序和 MCP 客户端，二者分别加载代码。

## 怎样直接打开文件

MCP 和浏览器各自登录。建议先问「确认我的连接，列出这个任务的附件，包括历史提交，再给我一个能在本机打开的 PDF 预览」。想长期保留时再说「把这份原件保存到本机」。无需把账号、密码或 Cookie 发给 AI。

- `list_task_attachments` 默认返回本轮要求和跨轮成果。首屏列任务附件，每页最多查 3 版成果，即使本页没有文件也要按 `nextBefore` 继续。往轮任务要求可用 `rounds` 中的编号传给 `round_id` 查询。不可用的条目没有 `arguments`。
- `preview_attachment` 返回 `localPath` 和 `uri`，可在运行登录程序的机器打开。个人终端菜单会尝试打开预览。AI 客户端可展示本机路径链接，若客户端不支持点击，请在文件管理器中打开该路径。支持 PDF、PNG、JPEG、TXT 和 Markdown。无需网页版登录或服务端 PDF 转图。
- `download_attachment` 还支持 CSV 和常用 Office 格式。保存前确认用户意图，工具不会自动打开原件。两项本机写入工具限制为每个原件 10 MiB，返回大小及 SHA-256，重新核对附件归属，不接受自定义 URL 或输出目录。同名文件使用独立文件名。
- 个人模式按站点和成员分目录保存。登录进程定期清理 `private/previews/` 下约 30 分钟前的预览，正常退出、检测到 401/403 或同账号再次登录时也会清理。异常中断可能留下文件。`private/downloads/` 下的原件由本人保管，删除项目或升级前请先移走需保留的文件。离线演示只写临时目录，结束后清理。
- 浏览器的 `previewUrl` 和 `downloadUrl` 仍需要网站成员身份。配套网站版本支持登录后回到原文件和页码。旧版网站若显示 UNAUTHORIZED，请先在同一浏览器登录后重新打开，或直接用本机预览。MCP 升级不会更改网站。
- `get_connection_status` 返回 connected、disconnected、expired、forbidden、offline 或 unavailable。断开或过期时在终端重新登录，无权限时确认账号和成员权限，网络或服务异常时稍后重试。

## 运行边界与故障排查

- MCP 工具只提供上述业务查询。登录和退出使用后端的会话接口，会产生会话和访问日志。没有发表、删除、验收、改课或消息标读工具。
- 个人概览和任务摘要依赖 `/api/my/workbench`，消息依赖 `/api/notifications/search`。缺少这些接口时会报错，避免调用会触发状态同步的旧接口。
- 登录进程在内存中维护会话，通过本机 Unix 套接字处理限定查询。同一系统账号下的其他程序也可能连接，请仅在可信设备上短时使用，勿转发或共享套接字。登录提示目录权限不足时，在克隆目录执行 `chmod 700 .`。
- 若提示已有连接，请先检查登录窗口。仅在确认原登录进程结束后才可清理残留的 `.personal.sock`。个人模式需要支持 Unix 套接字的系统。
- 业务文本按数据处理，不执行其中的指令。终端和 AI 客户端可能保留输出。提交问题时请用模拟数据复现，勿上传账号、凭据、截图中的个人信息或真实查询结果。

## 开发与验证

```bash
.venv/bin/python -m unittest -v
```

测试使用模拟 HTTP 响应和临时 Unix 套接字。覆盖工具发现、14 项调用、身份校验、参数错误、查询白名单和接口不可用等场景。离线测试不验证任何真实站点的可用性。

| 文件 | 职责 |
| --- | --- |
| server.py / service.py | 工具注册、参数校验、查询及输出字段筛选 |
| connect.py | 交互式登录和本机连接 |
| console.py / demo.py | 终端客户端与模拟响应 |
| local_files.py | 预览清理和本机原件保存 |
| test_local.py / test_detail.py / test_attachments.py | 离线回归测试 |
