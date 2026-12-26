# 远程 MCP 隔离接入检查表

> [首页](../../README.md) / [文档总索引](../README.md)

> **本地实验，尚未上线。** 本页描述 v0.13.0 发布后在隔离环境开发的功能。正式版用户请以所连网站实际开放的入口和权限为准。

由站点管理员运行网关。成员只需已有的 AI 客户端和网站账号。网关默认关闭，本文不提供正式站连接地址。

## 1. 核对测试环境

使用配套的实验版网站源码、独立测试域名、临时数据库与模拟账号。确保域名指向隔离环境。站点的 `APP_DOMAIN` 只填域名，`APP_URL` 和 `BETTER_AUTH_URL` 如设置，应为同一 HTTPS 源。数据库密码及网站密钥单独生成，不复制正式环境的配置。

在隔离网站进程中启用 `MCP_CONNECT_ENABLED=1` 并显式设置 `MCP_CONNECT_TRIAL=1`，导出器也须显式传入 `--trial`。域名包含 “test” 或 “staging” 不会自动启用此设置。回环地址自动采用测试名，普通 HTTPS 站点默认沿用正式名。此标识只区分接入配置，仍需单独隔离账号、数据库和网关授权。以受信测试域名替换示例占位地址，在 MCP 仓库根目录用新目录测试导出。

```sh
node adapters/dsh/export-remote.mjs https://trial.example.org ./dsh-trial --trial
node adapters/dsh/sync-remote.mjs --check ../site/web
```

本机 36443 专用站按 [RC2 检查表](DEV3-TRUSTED-STAGING.md)核对 `henubci_trial_rc2`。其余隔离环境核对测试服务 `henubci_trial_b`、插件 `henubci-dsh-remote-trial-b`、Skill `henubci-trial-b-remote`。非回环测试域名的凭据名带 `_TRIAL_B`，对话布置另加 `_CHAT`。以接入页显示的完整名称为准。保留原正式配置，检查两份配置可并存。不要向云端客户端发送测试链接。

可选的 [DSH 仅查询索引](DSH-MARKET.md) 由网站同源提供。未配置 `MCP_DSH_INDEX_REPOSITORY` 或索引校验失败时保留本站 ZIP。不要将开发版本填入只接受稳定版的 `MCP_BUNDLE_VERSION`。

在 MCP 仓库根目录构建本地 Linux amd64 镜像。容器内以非 root 账号运行，依赖以哈希锁定。

```sh
bash mobile/build.sh henubci-gateway:local-ai-connect
```

在网站仓库 `web/` 目录核对合并结果。确认网关镜像与上一步构建的本地标签一致。以下命令只检查配置，不启动容器。

```sh
docker compose -f compose.yaml -f compose.connect.yaml config --services
docker compose -f compose.yaml -f compose.connect.yaml config --images
```

基础配置没有 gateway。显式附加 `compose.connect.yaml` 才会启用接入页、挂载 `connect.caddy` 并以 `mobile.gateway:factory` 启动单进程网关。如使用统计代理，先附加统计配置，再附加接入配置。网关使用本机已有镜像，禁止自动拉取，不映射宿主端口。不要用默认的移动网页入口代替网关。

## 2. 核对路由和授权

- Caddy 保留原 Host，只转发 `/connect/mcp`、`/connect/oauth/` 下的 authorize、consent、manage、register、token、revoke 以及下列两份发现文档。网站登录、已有 Claude 和根发现路由继续走原服务。
- 未授权访问 MCP 应返回 401。挑战指向 `/.well-known/oauth-protected-resource/connect/mcp`，授权服务元数据位于 `/.well-known/oauth-authorization-server/connect/oauth`。两者与网站同源，使用 S256。
- 在 `HENUBCI_PUBLIC_CLIENTS` 中用 JSON 对象显式登记客户端编号或标识 URL 与 HTTPS 回调的一一映射，例如 `{"test-client":"https://client.example.org/oauth/callback"}`。只填写你已核对的客户端地址。网关不访问标识 URL。动态注册每次仅允许一个回环回调或一个与预登记值完全一致的 HTTPS 回调。
- 接入反重力时，将 `{"antigravity":"https://antigravity.google/oauth-callback"}` 合并到上述映射，保留已有客户端。使用内存授权存储时，重启网关后需重新授权。
- 接入中心的云端入口还需使用对应的回调。Claude 使用 `https://claude.ai/api/mcp/auth_callback`。ChatGPT 使用 `https://chatgpt.com/connector_platform_oauth_redirect` 或 `https://chatgpt.com/connector/oauth/<id>`，后者填本应用实际编号，不使用通配符。仅在隔离环境检查配置与跳转，不向云端发起实际授权。
- 基础接入只提供 2 项基础查询或 32 项业务查询。保持 `MCP_GATEWAY_DRAFTS`、`MCP_GATEWAY_CHAT`、`MCP_TASK_WRITES` 和 `MCP_CHAT_CREATE` 为 0。网关通过内网 `http://app:3000` 核验网站会话。确认公网对 `/api/mcp/remote-grant` 返回 404。
- 保持单实例、单 worker。请求体上限 1 MB，动态注册每分钟最多 60 次，临时客户端最多 512 个。避免记录请求参数、正文、Cookie、密钥和授权头。不支持 OAuth 的客户端只可通过凭据管理器注入短期个人令牌。
- 通过 `mobile.gateway:factory` 启动的网关内置 `GET /healthz`（及 `HEAD /healthz`）就绪检查接口，仅返回固定最小 JSON（`status`、`service`、`mode`、`resource`），不含密钥或会话数据，仅供容器内探针使用，**不要**在公网反代中对外暴露，也不要代替 OAuth 发现文档验收。

## 3. 可选能力

在 `compose.connect.yaml` 后按需叠加以下文件。两项默认关闭，可分别测试。每个密钥使用独立的 32 字节随机值，编码为 64 个小写十六进制字符。不要复用网站密钥，也不要将真实值写入仓库、日志或打包文件。

- **短时对话布置**　`compose.connect.chat.yaml` 启用网站的任务写入和对话布置、网关的 `MCP_GATEWAY_CHAT`。网站与网关共享专用的 `MCP_REMOTE_CHAT_SECRET`。禁止同时启用旧版草稿模式。仅当本人明确选「对话布置」时，允许客户端在 15 分钟内对本次授权新建的任务或公告提交决定。OAuth 和个人令牌均适用。网站无法独立核验聊天原文，须信任客户端。
- **记住查询授权**　`compose.connect.remember.yaml` 需要 `MCP_OAUTH_STORE_KEY` 与 `MCP_OAUTH_DIR`。后者填代码目录外的专用绝对路径，预先创建目录，属主 `65532:65532`，权限 `0700`。容器内 `MCP_OAUTH_STORE` 指向 `/state/grants.sqlite3`。仅本人勾选记住的 OAuth 查询授权可加密保存，最长 30 天，受网站会话有效期限制。禁止多进程共享或从备份回滚授权库。卸载前先撤销授权，避免下次挂载时恢复旧连接。

## 4. 验收和停用

在基础只读配置下，从容器内确认 `GET /healthz` 返回 `200`，且 `mode` 为 `read_only`。再分别验证以下流程。

1. 用两个模拟成员测试查询隔离、权限缩减、拒绝、刷新轮换、重放、撤销与注销。在 `/connect/oauth/manage` 检查设备备注、单项与全部撤销。同一成员重新授权相同客户端编号时替换已有连接。检查个人令牌上限为 5 个，最近调用按本人有效连接汇总，最多 12 条，撤销或重启后不再显示。
2. 开启记住功能后重启网关，确认仅记住的查询授权可继续使用。个人令牌、临时查询和对话布置授权均应失效。退出登录或撤销后，即使再次重启也应无法使用原授权。
3. 开启对话布置后，用四份独立模拟草稿分别测试确认、拒绝、超时和暂缓。按原编号核对回执与数据库。只允许确认的一份发布一次。暂缓和等待超时均可保留草稿，须重新展示原预览才可继续。不同授权不能接手。
4. 核对反代只开放白名单路径，使用独立域名和临时数据。演练停用与恢复，保留单进程运行限制和授权失效规则。

真人无辅助测试由已登录成员点击开始，完成添加、重载及独立授权，看到正确的模拟课表后本人结束。逐端保留首测、重测、中止和失败原因。不得预导入、代授权、代答，也不得把旧授权、其他客户端或上轮的查询算入本轮。界面检查和脚本耗时单列。详见[三步接入](../clients/CONNECT.md#clients)。

停用时移除可选代理路由并关闭接入页，停止该隔离环境的网关。保留网站、数据库及其他路由。此功能无新增数据库迁移。

## 5. Windows 客户端接入与本机回环说明

- Windows 成员优先使用远程 MCP（HTTPS + 浏览器 OAuth 或凭据管理器注入 PAT），无需安装 Python/uv，也不依赖 Unix Domain Socket。
- 若在 Windows 上运行本机桥接（`connect.py`），传输层会自动从 `AF_UNIX` 回退到受限回环 IPC（`henubci_mcp/runtime/ipc.py`）：仅绑定 `127.0.0.1` 临时端口，每次会话生成 256-bit 随机 Bearer 令牌并写入 `.personal.ipc.json`（权限限制为 `0o600`），仅允许本机当前用户会话使用，退出后自动清理，不监听局域网或公网接口。
