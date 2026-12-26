# 启动器说明（`launchers/`）

> [首页](../README.md) / [文档总索引](../docs/README.md)

日常使用只需要关注前两个脚本，其余脚本按需使用即可。所有脚本都会自动切换到仓库根目录执行。

## ⭐ 首次安装与日常使用

| 脚本 | 用途 | 适用场景 |
| --- | --- | --- |
| `安装.command` | 创建 `.venv`、同步锁定依赖并跑一次离线自检 | 首次安装或核对依赖 |
| `控制中心.command` | 打开终端控制中心（登录、查简报/周报、管理会话） | 日常使用，需保持窗口开启 |
| `图形控制中心.command` | 可选 PySide6 桌面控制中心（首次会提示安装 Qt） | 偏好图形界面的 macOS 用户 |
| `henubci.command` | 命令行工具入口（查询、生成配置、任务确认/上传） | 终端或脚本调用 |

## 🧪 离线模拟体验（`launchers/demo/`）

无需账号、不连正式站，全部使用本地模拟数据：

| 脚本 | 用途 |
| --- | --- |
| `demo/离线演示.command` | 运行终端模拟查询（`tools/console.py --demo`） |
| `demo/离线控制中心.command` | 打开离线模拟终端控制中心 |
| `demo/离线图形演示.command` | 打开离线模拟图形控制中心 |

## 🔧 进阶与辅助脚本

| 脚本 | 用途 |
| --- | --- |
| `登录.command` | `控制中心.command --login` 的快捷入口 |
| `本人查询.command` | 登录后直接打开本机终端查询（不调用大模型） |
| `Codex查询.command` | 快速以模拟或本人连接模式启动 Codex CLI |
| `对话配对.command` | 开启本机对话配对（`henubci.command pair --match`） |
| `版本管理.command` | 多版本并排目录切换与回滚（`tools/versions.py`） |
| `setup-ocr.command` | 编译 macOS Apple Vision 本机 OCR 组件 |
