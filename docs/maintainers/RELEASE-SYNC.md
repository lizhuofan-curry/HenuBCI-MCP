# 正式发布后自动同步两个 MCP 目录

> [首页](../../README.md) / [文档总索引](../README.md)

日常只需在 GitHub 发布一个新的 **Latest 正式 Release**。保留仓库现有的 `vX.Y.Z` 标签格式和版本约定。推送标签、普通提交、草稿或 RC 预发布不会直接更新市场。

## 发布者操作

1. 使 `pyproject.toml` 的版本、`service.VERSION`、`uv.lock` 和正式标签一致。例如标签 `v1.2.3` 对应项目版本 `1.2.3`。修改项目版本后执行 `uv lock` 并提交，先合并进 main。
2. 在 GitHub Releases 为 main 历史中的正式提交选择或创建标签，发布为最新稳定版，关闭预发布。无须手动上传 ZIP 或 MCPB。不要锁定 Release 附件，自动流程需要追加文件。
3. 在 [Sync stable MCP release](https://github.com/lizhuofan-curry/HenuBCI-MCP/actions/workflows/market-sync.yml) 查看准备、上传、Registry 三个任务。在对应 Release 查看新增的 `.zip`、`.mcpb`、两份 `.sha256`、`server.json` 和 `lhm.plugin.json`。
4. 核对 [Registry 最新记录](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.lizhuofan-curry%2Fhenubci-mcp/versions/latest) 的版本及 `fileSha256`。已配置的发布 Mac 每 15 分钟检查一次，成功后可在 [LobeHub](https://lobehub.com/mcp/lizhuofan-curry-henubci-mcp) 查看。页面有缓存，可在[中文详情接口](https://market.lobehub.com/api/v1/plugins/lizhuofan-curry-henubci-mcp?locale=zh-CN)的 URL 末尾加 `&version=1.2.3` 查询指定版本。

一次离线期间发布多版时自动跟进最新稳定版，不回填所有历史版本。若标签或版本设置错误，先修正并使用新的正式版本号。不要修改已经对外发布的同名安装包。

## 两条发布路径

- **GitHub Actions** 监听 `release.published`，另每 6 小时检查一次 Latest，以补偿由 GitHub Token 创建 Release 等未产生下游事件的情况。计划运行可能延迟。允许从 main 手动运行，默认 `dry_run=true`，重建并验证当前 Latest、测试 Registry OIDC 登录，不写 Release 或市场。手动补发选择 `false`。手动演练产物与早期手工打包的字节可能不同，请勿替换既有文件。
- 准备任务只有读取权限。对正式标签运行测试，从 Git 追踪文件中筛选源码，排除私有目录和本机配置。验证安装包能启动，读取默认、模拟、任务三种模式，验证模拟简报。仅默认工具和公开的模板、指南元数据进入 LobeHub。版本以项目诊断值为准，避免误用 SDK 版本。
- 上传任务只使用 `contents: write` 添加缺失附件。已有同名文件要求哈希相同。自 v0.8.0 起，uvx 安装链接绑定生成的 ZIP 摘要，已有同名 ZIP 必须逐字节一致。最后发布 LobeHub 清单。Registry 任务独立使用 [GitHub OIDC](https://modelcontextprotocol.io/registry/github-actions)，无长期发布密钥，逐版本回查。仓库根目录 `server.json` 和 `packaging/mcpb/manifest.json` 是首次正式版本的模板。每次构建均在独立目录更新版本、下载链接和哈希，实际发版以 **Release 附件** 为准，不向 main 自动提交。
- **LobeHub** 使用发布者自己的 Mac 和官方 CLI 用户登录，读取公开 GitHub API，核对 Release 版本、仓库地址、附件 SHA-256、条目标识、安装参数及当前所有权。在临时目录调用 `lhm plugin update`，不执行网上下载的脚本，也不读取 HenuBCI 登录会话。两条路径独立，Mac 休眠不影响官方 Registry。若 Registry 暂时故障，LobeHub 仍可跟进已经上传的清单。
- 只同步 `lizhuofan-curry/HenuBCI-MCP`。修改命名空间、安装参数、目录结构或工具规则后应更新脚本及发布 Mac。新版本的功能与说明需在发布前由维护者确认。

## 发布 Mac 的状态与恢复

仅由维护者安装一次。需要 Python 3.11+、Node.js 22+、npm、已登录的 LobeHub 市场 CLI 和已认领的条目。仅在受信任的 main 工作区中运行。普通使用者无需安装。安装不会把任何个人令牌传给 GitHub。

```bash
python3.12 scripts/release/install_mac.py
base="$HOME/Library/Application Support/cn.henubci.mcp.lobehub"
cat "$base/status.json"
launchctl print "gui/$(id -u)/cn.henubci.mcp.lobehub"
```

`status=verified` 表示已核对当前版本。`checkedAt` 为 UTC 检查时间。相同版本命中本机缓存时只读 GitHub，在 `action` 显示 already verified。`retry` 表示等待后续检查，查看 `reason`。如需强制重新核对（不会重新发布相同版本），可执行下列只读命令。

```bash
base="$HOME/Library/Application Support/cn.henubci.mcp.lobehub"
python3.12 -B "$base/lobe_sync.py" --dry-run
```

- **会话失效**　使用 `"$base/node_modules/.bin/lhm" login` 完成本机登录，若发布者绑定失效再执行 `"$base/node_modules/.bin/lhm" github connect`。只需公开仓库核验范围。无需把登录文件放入 Secrets。
- **离线或平台错误**　登录用户联网后下一轮自动再试。手动触发一次用 `launchctl kickstart "gui/$(id -u)/cn.henubci.mcp.lobehub"`。如果平台接受了更新但回读失败，下次只做核对。
- **凭据或版本冲突**　检查发布者账户、Latest、项目版本和两个附件清单。不执行回退或覆盖。如变更发布程序，在同一台 Mac 从核验过的版本重新运行安装命令。
- **暂停**　运行 `launchctl bootout "gui/$(id -u)/cn.henubci.mcp.lobehub"`，要阻止下次登录时自动启动，将 `~/Library/LaunchAgents/cn.henubci.mcp.lobehub.plist` 移出 LaunchAgents 目录。GitHub 上单独禁用市场工作流不影响本地 MCP。


## v0.8.0 起的验收

构建时在空目录运行 uvx 安装刚生成的 ZIP，校验模拟数据标识、工具和全部模板及静态指南。LobeHub 安装参数固定为官方 GitHub Release 的 ZIP 地址及其 SHA-256。增加模板参数或指南时同步更新 scripts/release/common.py 和发布 Mac。发布后核对公开版本的 promptsCount、resourcesCount 和 Python 安装方式。旧版 0.7.1 仍支持只读演练。旧版发布脚本不识别新版清单，请在新版本发布前先更新发布 Mac。
