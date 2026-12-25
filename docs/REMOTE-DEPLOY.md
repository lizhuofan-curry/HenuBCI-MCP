# 远程 MCP 部署检查表

这份文档说明如何把 HenuBCI MCP 放到服务器，让其他人在 AI 客户端直接连接。它不执行部署，也不包含密钥。

## 组件

- `lab-schedule` 网站负责登录、成员权限和业务 API
- `mobile.gateway:factory` 提供 `/connect/mcp`、OAuth 授权、动态客户端注册和 Streamable HTTP
- HTTPS 反向代理只转发 MCP 与 OAuth 路由，保留原有网站路由

## 服务器配置

```env
PUBLIC_HOST=schedule.henubci.cn
BETTER_AUTH_URL=https://schedule.henubci.cn
MCP_CONNECT_ENABLED=1
MCP_TASK_WRITES=0
MCP_CHAT_CREATE=0
```

先只开放查询。完成远程 OAuth、权限、撤销、超时和日志检查后，再按原计划单独评审 `MCP_TASK_WRITES`。`MCP_CHAT_CREATE` 需要同时开启 `MCP_TASK_WRITES`，默认关闭。

## 代理路由

把以下路径转到独立 gateway 容器，其他路径继续交给网站：

- `/connect/mcp`
- `/connect/oauth/*`
- `/.well-known/oauth-protected-resource/connect/mcp`
- `/.well-known/oauth-authorization-server/connect/oauth`

代理必须使用 HTTPS，限制请求体、并发和超时，不记录查询参数、请求体、Cookie 或 Authorization。gateway 只监听内网，容器以非 root 用户运行。

## 发布前检查

1. 用隔离成员账号从 Codex、反重力、DSH 各连接一次，确认浏览器 OAuth 和撤销。
2. 确认客户端配置是远程格式。配置中不能出现 `command: henubci-mcp`、`--remote` 或本机绝对路径。
3. 检查 `initialize` 返回的 instructions 和 `henubci://guide/start-here`，确认回答包含结论、要点、来源和缺口。
4. 回查服务日志，确认没有密码、Cookie、令牌或业务正文。
5. 通过所有本地集成测试和正式环境只读验收后，才考虑打开写权限。

当前开发版仍未部署到正式站点。`https://schedule.henubci.cn/connect/mcp` 只有在上述服务和代理实际上线后才可连接。
