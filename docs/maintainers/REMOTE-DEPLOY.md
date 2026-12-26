# 远程 MCP 隔离接入检查表

> [首页](../../README.md) / [文档总索引](../README.md)

dev6 由站点管理员运行网关。成员只需已有的 AI 客户端和网站账号。网关默认关闭，本文不提供正式站连接地址。

## 1. 核对测试环境

使用配套 dev6 网站源码、独立测试域名、临时数据库与模拟账号。确保域名指向隔离环境。站点的 `APP_DOMAIN` 只填域名，`APP_URL` 和 `BETTER_AUTH_URL` 如设置，应为同一 HTTPS 源。数据库密码及网站密钥单独生成，不复制正式环境的配置。

在 MCP 仓库根目录构建本地 Linux amd64 镜像。容器内以非 root 账号运行，依赖以哈希锁定。

```sh
bash mobile/build.sh henubci-gateway:0.13.0.dev6
```

在网站仓库 `web/` 目录核对合并结果。以下命令只列服务，不启动容器。

```sh
docker compose -f compose.yaml -f compose.connect.yaml config --services
```

基础配置没有 gateway。显式附加 `compose.connect.yaml` 才会启用接入页、挂载 `connect.caddy` 并以 `mobile.gateway:factory` 启动单进程网关。如使用统计代理，接入配置放在最后。网关使用本机已有镜像，禁止自动拉取，不映射宿主端口。不要用默认的移动网页入口代替网关。

## 2. 核对路由和授权

- Caddy 保留原 Host，只转发 `/connect/mcp`、`/connect/oauth/` 下的 authorize、consent、manage、register、token、revoke 以及下列两份发现文档。网站登录、已有 Claude 和根发现路由继续走原服务。
- 未授权访问 MCP 应返回 401。挑战指向 `/.well-known/oauth-protected-resource/connect/mcp`，授权服务元数据位于 `/.well-known/oauth-authorization-server/connect/oauth`。两者与网站同源，使用 S256。
- 浏览器授权仅支持单个动态注册的回环回调，或管理员用 `HENUBCI_PUBLIC_CLIENTS` 预登记的固定 HTTPS 回调。后者需要另行在隔离环境的网关容器中传入映射。禁止根据客户端自报名称自动信任回调。
- 连接默认仅提供 2 项基础查询或 32 项业务查询。保持 `MCP_GATEWAY_DRAFTS`、`MCP_TASK_WRITES` 和 `MCP_CHAT_CREATE` 为 0。用两个成员验证权限、首查、拒绝、刷新轮换、撤销和注销。不支持 OAuth 的客户端只可通过凭据管理器注入短期个人令牌。
- 网关通过内网 `http://app:3000` 核验网站会话。所有授权保存在进程内，重启会使客户端注册、授权和个人令牌失效。保持单实例、单 worker。请求体上限 1 MB，动态注册每分钟最多 60 次，临时客户端最多 512 个。避免记录请求参数、正文、Cookie 或授权头。
- 通过 `mobile.gateway:factory` 启动的网关内置 `GET /healthz`（及 `HEAD /healthz`）就绪检查接口，仅返回固定最小 JSON（`status`、`service`、`mode`、`resource`），不含密钥或会话数据，仅供容器内探针使用，**不要**在公网反代中对外暴露，也不要代替 OAuth 发现文档验收。

## 3. dev6 隔离验证 -> 正式开放检查清单

按顺序逐项核实，任意一项未通过则保持隔离态，不开放正式站：

1. **隔离环境构建与就绪**：独立域名、独立库与密钥；`compose.connect.yaml` 配置校验无误；容器内 `GET /healthz` 返回 `200` 且 `mode` 为 `read_only`。
2. **路由与发现核对**：未授权访问 `/connect/mcp` 返回 `401` 且挑战指向同源发现文档；两份 `.well-known` 文档返回 S256 与预期 scope；公网仅暴露白名单路径。
3. **双账号安全边界**：保持 `MCP_GATEWAY_DRAFTS`、`MCP_TASK_WRITES`、`MCP_CHAT_CREATE` 为 `0`；验证只读 2 项 / 业务查询 32 项、拒绝授权、刷新令牌轮换、单端撤销、全部撤销、网站登出失效以及 PAT 上限（5 个）与过期失效。
4. **多端真人计时验收**：覆盖目标客户端，记录从打开「AI 接入中心」到首次查到今日课表的真实耗时、授权方式、重载步骤与失败原因（不以脚本或模拟数据代替）。
5. **正式开放与回滚预案**：确认正式站域名、单进程单 worker 限制与重启失效边界；在反代侧保留可一键移除的可选路由配置，确保异常时可在不触动主站与数据库的前提下快速停用。

## 4. Windows 客户端接入与本机回环说明

- Windows 成员优先使用远程 MCP（HTTPS + 浏览器 OAuth 或凭据管理器注入 PAT），无需安装 Python/uv，也不依赖 Unix Domain Socket。
- 若在 Windows 上运行本机桥接（`connect.py`），传输层会自动从 `AF_UNIX` 回退到受限回环 IPC（`henubci_mcp/runtime/ipc.py`）：仅绑定 `127.0.0.1` 临时端口，每次会话生成 256-bit 随机 Bearer 令牌并写入 `.personal.ipc.json`（权限限制为 `0o600`），仅允许本机当前用户会话使用，退出后自动清理，不监听局域网或公网接口。

## 5. 验收和停用

从已登录成员打开「AI 接入中心」开始，到客户端首次正确回答本人今日课表为止，按端记录实际耗时。单独标记授权方式、重载操作和失败原因。界面检查、脚本计时和真人无辅助测试分开记录。详见[三步接入](../clients/CONNECT.md#clients)。

停用时移除可选代理路由并关闭接入页，停止该隔离环境的网关。保留网站、数据库及其他路由。此功能无新增数据库迁移。
