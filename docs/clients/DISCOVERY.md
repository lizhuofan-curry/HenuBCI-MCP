# 在 AI 客户端按需加载工具

> [首页](../../README.md) / [文档总索引](../README.md)

动态发现通过 `--dynamic` 启用。默认启动参数不变。固定组可用逗号组合，建议跨客户端使用 [固定组合](CLIENTS.md)。动态模式只用于单个 stdio 会话，不能与 `--profile` 同时使用。

## 用模拟数据试一次

在安装目录运行以下命令。第一行打印客户端配置，第二行列出分组。两条命令都不会改写客户端配置。

```sh
./launchers/henubci.command --demo config --dynamic --format toml
./launchers/henubci.command --demo catalog --dynamic
```

将生成的配置用于独立测试客户端，启用 [HenuBCI Skill](ECOSYSTEM.md) 后，可以先问「用模拟数据找组会时间」，再问「追溯模拟任务 #7 的附件证据」。

1. 首次连接只展示 `diagnose_connection`、`get_connection_status`、`get_my_dashboard`、`discover_tools` 和 `load_tool_group`。
2. `discover_tools()` 返回当前组、各组用途和数量。指定 `group="meeting"` 只列名称。发现和切换都不请求个人数据。
3. `load_tool_group(group="meeting")` 让服务发送 `notifications/tools/list_changed`。宿主重新请求 `tools/list` 后才能看到新工具的参数。组会默认按净空闲时长计算。
4. 切到 `evidence` 后，可调用 `get_task_full_context`。此时服务拒绝已经隐藏的组会工具。相同组重复加载不发送通知。
5. 切回 `home` 收起工具。已注册的处理函数在当前进程中复用。收起不会登出、取消待确认操作或中断已开始的请求。新进程从首页开始。

## 场景和权限

| 启动方式 | 场景 |
| --- | --- |
| `--dynamic` 或 `--dynamic --demo` | `daily` 日常、`meeting` 组会、`evidence` 证据、`calendar` 排期、`records` 记录、`files` 附件、`watch` 关注、`research` 知识检索、`reports` 周月报 |
| `--dynamic --tasks` | 在上面九组之外增加 `workflow` 交付建议、 `assign` 分工、`manage` 任务管理、`delivery` 交付、`personal` 个人事务、`uploads` 上传、`receipts` 回执、`chat` 对话摘要 |

查看完整目录可用 `./launchers/henubci.command catalog --dynamic --tasks`。普通模式下服务不展示也不接受任务组。文件保存、缓存清理和关注等仍可能影响本机。任务模式与模拟模式互斥，仍需本人授权登录、业务权限和原有确认流程。若结果不明，按原编号查回执，勿重复发起。

## 首次工具列表实测

在 v0.11.0.dev1 本地复测中，两种模式均开启 `--tasks`。动态模式首次列出的工具从 88 项降至 5 项，工具定义 JSON 减少 **97.0%**。

| 启动参数 | 首次可见工具 | 工具定义 JSON（UTF-8） |
| --- | ---: | ---: |
| `--tasks` | 88 项 | 79,290 字节 |
| `--tasks --dynamic` | 5 项 | 2,379 字节 |

测量环境为 Python 3.12.15 和 MCP Python SDK 1.30.0。仅统计首次 `list_tools()` 返回的工具定义数组，按紧凑 JSON 序列化，不含协议封装、Skill 文本或后续切组开销。该比例不能直接换算为模型 token、费用或响应时间的降幅。

<details>
<summary>在项目根目录离线复测，无需登录</summary>

```sh
.venv/bin/python -B - <<'PY'
import asyncio
import json
from server import make_server

async def measure():
    sizes = []
    for dynamic in (False, True):
        tools = await make_server(tasks=True, dynamic=dynamic).list_tools()
        data = [t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in tools]
        size = len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        sizes.append(size)
        print(f"{dynamic=}, {len(tools)} 项, {size:,} 字节")
    print(f"减少 {1 - sizes[1] / sizes[0]:.1%}")

asyncio.run(measure())
PY
```

</details>

## 客户端没有刷新时

先检查客户端是否收到通知并重新请求列表。可用 `diagnose_connection(client_tool_count=5)` 核对当前组和数量，参数换成该服务在客户端实际可见的工具数。如果客户端只在启动时读取工具列表，去掉 `--dynamic`，选择固定组或完整模式。

| 固定参数 | 工具数 |
| --- | ---: |
| `--profile daily` | 12 |
| `--profile meeting` | 9 |
| `--profile evidence` | 11 |
| `--profile meeting,evidence` | 18 |
| `--tasks --profile delivery` | 18 |
| `--profile research` | 9 |
| `--profile reports` | 8 |
| `--tasks --profile workflow` | 20 |
| `--tasks --profile chat` | 82 |

上方 9 个基础场景和 8 个任务场景均可固定加载。多个组用英文逗号连接，不加空格，工具自动去重。组合包含任意任务组时必须带 `--tasks`，只有基础组时必须去掉它。固定组和动态组中的 `get_task_changes` 默认仅比较，显式传 `advance=true` 才推进本机基线。未分组的旧入口保留原默认值。

固定组不带两个动态入口。完整模式保持基础 45 项、带 `--tasks` 共 89 项。动态模式的每组数量包含首页入口，多个组会共享同一工具。
