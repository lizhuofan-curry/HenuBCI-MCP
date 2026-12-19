# HenuBCI-MCP


通过 MCP 的标准输入输出（stdio）查询课程、共同空闲、任务、工作记录和个人消息。适用于 macOS 和 Linux，要求 Python 3.11 及以上。个人模式仅供单人本机使用。

**第一次体验请选离线演示。** 它运行真实的 MCP 客户端和服务进程，用模拟数据响应八个工具。无需实验室账号、API 密钥或大模型。安装依赖需要网络。

## 快速开始

安装 Git 和 [uv](https://docs.astral.sh/uv/getting-started/installation/) 后，在终端运行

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
| `get_my_dashboard` | 本人今日课程、待交、临期、待验收数量 | 无参数 |
| `get_my_schedule` | 本人指定日期的课程和地点 | `day` 为 YYYY-MM-DD，默认北京时间今天 |
| `search_members` | 按姓名搜索，最多返回 10 个姓名与内部编号 | `name`，重名时请确认 |
| `find_common_free_time` | 本人与指定成员的课表空闲交集 | `day`、`member_ids`，可选 `minimum_minutes` |
| `list_tasks` | 本人当前轮次任务，每页 20 条 | `section` 可选 todo、due、review，按 `nextOffset` 翻页 |
| `get_task_detail` | 筛选指定页的当前轮次摘要，无附件或历史正文 | `task_id` 和与列表一致的 `section`、`offset` |
| `list_work_records` | 本人记录的标题、状态和时间 | 传入上一页的 `nextCursor` 作为 `cursor` |
| `list_notifications` | 搜索本人消息，正文最多 250 字，查询不标读 | `unread`、`keyword`、`before` |

todo 表示待交，due 表示未来 24 小时内待交，review 表示待本人验收。空闲只反映教学课表，不能排除个人另有安排。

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

测试使用模拟 HTTP 响应和临时 Unix 套接字。覆盖工具发现、八项调用、身份校验、参数错误、查询白名单和接口不可用等场景。离线测试不验证任何真实站点的可用性。

| 文件 | 职责 |
| --- | --- |
| server.py / service.py | 工具注册、参数校验、查询及输出字段筛选 |
| connect.py | 交互式登录和本机连接 |
| console.py / demo.py | 终端客户端与模拟响应 |
| test_local.py | 离线回归测试 |
