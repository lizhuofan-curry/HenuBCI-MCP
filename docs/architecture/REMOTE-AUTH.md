# HenuBCI 远程 MCP 成员授权设计

> [首页](../../README.md) / [文档总索引](../README.md)

手机浏览器使用[同站只读 MCP](../../mobile/README.md)，登录由现有网站负责。[Claude 专用 OAuth 接入](../../mobile/CLAUDE.md) 使用独立的 `/ai/mcp`，支持本人查询和受限预览。本地实验的通用入口 `/connect/mcp` 见[接入与授权](../clients/CONNECT.md)。下面保留早期通用客户端原型与长期设计。请勿把网站 Cookie 复制给第三方客户端。

**通用实验客户端已实现进程内只读原型，未接入正式身份系统，未开放端口。** [模拟授权服务与资源端](../../examples/remote_lab.py) 由 [协议回归](../../tests/test_remote_lab.py) 通过 HTTPX ASGI 调用。执行 `.venv/bin/python -B -m unittest tests.test_remote_lab` 即可复测。

原型使用两个虚构成员，身份和同意结果由测试夹具注入。只有一个预注册客户端、一个回调、一个 tasks:read 范围和一个 list_my_tasks 查询。验证发现、同意与拒绝、S256、一次性授权码、资源绑定、过期、停用、跨身份隔离和撤销。授权服务使用内存字典，未验证真实浏览器登录、TLS、跨进程内省及实际账户授权。设计参考 [MCP 授权规范](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization) 和 [RFC 7636](https://www.rfc-editor.org/rfc/rfc7636)。

## 正式环境的设计目标

本地版继续走 stdio 和本人登录进程。远程试点只接入指定客户端及测试成员，不把桌面进程、Unix 套接字、个人 Cookie 或本机文件暴露给网络。本文的域名、路径与权限名称是设计示例。

## 请求如何到达业务层

```mermaid
sequenceDiagram
  participant C as MCP 客户端
  participant M as 远程 MCP 资源服务器
  participant A as 统一授权服务
  participant S as HenuBCI 身份与业务服务
  C->>M: POST /mcp (Streamable HTTP)
  M-->>C: 401 Bearer + resource_metadata
  C->>M: 读取受保护资源元数据
  C->>A: 发现授权端点，用浏览器发起授权码流程
  A->>S: 复用网站登录并检查成员启用状态
  A-->>C: 本人同意后回调，单次授权码
  C->>A: code + verifier + resource
  A-->>C: 短时访问令牌
  C->>M: Authorization Bearer + tools/call
  M->>A: 内省令牌、授权及撤销状态
  M->>S: 可信成员上下文 + 只读查询
  S-->>M: 通过对象权限检查的数据
  M-->>C: 最小响应 + 完整性标记
```

1. 资源标识固定为 `https://mcp.example.org/mcp`，提供 `/.well-known/oauth-protected-resource/mcp`，返回 resource、authorization_servers、scopes_supported。授权服务发布 RFC 8414 元数据。互联网入口只接受 HTTPS，严格校验 Host。对带 Origin 的请求执行允许列表检查，错误 Origin 返回 403。客户端发现只接受预配置的可信发行者及 HTTPS 端点。
2. 先采用预注册客户端与精确回调地址。浏览器授权码 + PKCE S256，客户端绑定随机 state、发行者、回调、resource、verifier 与一次授权请求，检查回调 state 和发行者。授权、换码均指定相同 resource。拒绝隐式授权和密码模式。网站登录只在授权站内完成，模型不接触凭据。每个客户端、成员、站点分别同意，展示读取范围与接收方。公开客户端不内置共享密钥。
3. 由成熟 OAuth 服务签发面向该资源的短期不透明令牌。试点建议访问令牌 10 分钟，默认不发刷新令牌。需要持续授权时再启用轮换、重用检测和授权族撤销。客户端存入系统凭据存储，禁止放在 URL、提示词、会话 ID 或日志。
4. 每次请求用已认证的服务端通道内省令牌。要求 active、预期发行者、正确受众、未过期、客户端匹配、授权仍有效。用 (issuer, subject) 映射内部成员，重新核验账号启用状态。检查所需权限全集，再由业务层检查每个对象。令牌无效返回 401，缺权限返回 403 insufficient_scope，无授权的对象按网站规则拒绝，不泄露对象内容。授权服务不可用时停止查询。
5. 优先在同一信任域复用现有只读业务函数并传入服务端构造的成员上下文。跨服务时使用独立服务身份和约束到下游受众的短期委托。禁止把收到的访问令牌直接转发给网站，禁止共享站长或试点成员的 Cookie。复用只读 snapshot 路径，避开会同步名单、更新任务状态的旧详情接口。
6. 每次 tools/list 按授权过滤，tools/call 再次检查。远程端不直接注册本地 TOOLS 全集。每个会话绑定发行者、资源、客户端、成员与授权编号。恢复 SSE 流也要重新校验。缓存按这些维度及对象权限版本隔离，试点不缓存正文和附件。无权访问立即丢弃待返回结果，通知中不含正文。

## 试点权限矩阵

| 工具组 | 拟用权限 | 业务限制 |
| --- | --- | --- |
| 个人课表、教学周 | schedule:read | 仅当前成员 |
| 成员搜索、组会推荐 | members:lookup + availability:read | 只取所选启用成员的空闲区间，隐藏学号 |
| 任务日历、任务详情 | tasks:read | 按网站成员可见范围复核每个任务和轮次 |
| 个人任务排期 | tasks:read + availability:read | 只对本人执行中的任务给建议 |
| 工作详情、历史 | work:self:read | 服务端确定所有者 |
| 个人周报 | work:self:read，指定任务还需 tasks:read | 只计本人提交及收到的验收 |
| 通知 | notifications:self:read | 不标读，不访问他人收件箱 |
| 附件正文 | tasks:read + attachments:read | 第二批再开放。每次鉴权，资源与轮次绑定，限制大小、数量和时长 |

个人工作台等跨域聚合需单独声明完整权限集合，未列工具一律关闭。本地预览路径、保存原件、缓存清理、登录控制、关注历史和本机统计不直接迁往远端。初期不对外提供写入权限。

## 撤销、审计和恢复

- 网站「已授权应用」按客户端显示授权范围、上次使用时间和撤销按钮。撤销时作废授权、访问令牌及刷新令牌，断开相关流并清理缓存。成员停用、解绑、权限变化同样触发。操作不影响其他成员。
- 审计仅记请求标识、成员内部代号、客户端、工具、时间、结果、授权拒绝类别及耗时。不得记录 token、Cookie、学号、任意参数、正文、附件与返回值。按成员与客户端限制请求次数、并发、响应体和读页预算。撤销后无法收回用户先前已经下载或分享的内容。
- 灰度开关默认关。先用隔离数据测试两位成员和两个客户端。回退先关闭远端入口、撤销试点授权、终止会话，保留本机 stdio 和网站服务。禁止降级到共享账号。

## 受控写入（V4）

本机 v0.7 开发版通过 stdio 发起预览，配套网站使用独立会话确认。下表的远程授权范围仍为设计，未开放远程 MCP 写入。

| 未来动作 | 拟用权限 | 确认页必须展示并在执行时复核 |
| --- | --- | --- |
| 布置任务 | tasks:create | 发布资格、标题、要求、截止、目标范围、附件和通知人数 |
| 分配或调整执行人 | tasks:assign | 发布人权限、增删名单、个人分工、轮次和已有成果影响 |
| 提交成果 | submissions:create | 本人执行资格、目标任务与轮次、正文、附件摘要、版本和逾期状态 |
| 验收或退回 | reviews:decide | 当前验收资格、成果版本、决定、意见和可能的自动完成 |
| 手动完成任务 | tasks:complete | 发布人权限、当前轮、未交人员、已有验收、完成后果，按站点规则执行 |

先生成只读预览。在可信网站由本人逐项确认，绑定用户、授权、目标、内容摘要、预期版本和短期一次性确认编号。模型参数或文档中的“同意”无效。执行事务重新检查角色、状态、版本和输入摘要，幂等键防止重试重复提交或发通知。冲突重新预览，超时先查操作结果，禁止盲重试。提交、验收和整轮完成分别返回实际业务结果。删除、撤销任务等高风险动作不在首批范围内。

## 上线前待验证

用两个成员交叉访问本人工作记录、他人通知、无权附件和旧轮次。分别验证错误受众、伪造回调、缺失 PKCE、重放授权码、授权撤销、账号停用、跨会话续流、缓存隔离、服务不可用及只读前后数据库业务状态。全部通过后再决定是否开通试点。当前本地测试不覆盖真实远程 OAuth。

设计依据见 [MCP Authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization)、[MCP Security Best Practices](https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/security_best_practices) 和 [OAuth 2.0 Security BCP](https://www.rfc-editor.org/rfc/rfc9700.html)。

## v0.9.0-rc.1 可配置的资源端

[ASGI 工厂](../../henubci_mcp/remote.py) 与上面的模拟发证服务分开。只提供 `get_remote_identity`，返回绑定成员编号。它不读取本机登录文件，不加载 88 个本机工具，未接入正式账号权限或远程业务写入。

授权服务须预先注册资源服务器和调用方，支持 HTTPS、Basic 客户端认证和访问令牌内省。资源端每请求查询一次，拒绝重定向、超时、非活动令牌、签发方或受众不符、错误客户端、未绑定主体及过期授权。本站要求单一受众，且内省返回 iss、sub、client_id、aud、exp、active、明确的 Bearer token_type 和包含 mcp:identity 的 scope。资源端拒绝缺少令牌类型以及携带 cnf 的发送方绑定令牌。服务端应只对访问令牌返回有效，禁止把刷新令牌当访问令牌。协议参考 [RFC 7662](https://www.rfc-editor.org/rfc/rfc7662.html) 和 [MCP 授权规范](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization)。

所有配置使用 `HENUBCI_OAUTH_` 前缀，由服务进程单独注入，不写入仓库、命令行或客户端配置。

| 后缀 | 用途 |
| --- | --- |
| ISSUER、INTROSPECTION_URL | 可信发行方和固定内省端点，必须使用 HTTPS |
| RESOURCE | 完整资源地址，路径为 /mcp。TLS 代理须保留对应的 Host |
| CLIENT_ID、CLIENT_SECRET | 资源服务器调用内省接口的凭据 |
| ALLOWED_CLIENT | 允许的 MCP 客户端编号，与上面的资源服务器身份区分 |
| MEMBERS | 经管理员核实的主体到成员编号的 JSON 映射，模拟格式为 `{"fixture-a":1}` |

在隔离环境提供全部配置后，可用 `.venv/bin/uvicorn henubci_mcp.remote:remote_app --factory --host 127.0.0.1` 加载。默认不启动。[边界测试](../../tests/test_review.py) 在进程内模拟内省响应，验证 HTTP 401、403、已绑定主体、撤销及故障拒绝。另外使用独立的本机 oidc-provider 及临时证书完成了 HTTPS 联测。无头 Chrome 用虚构身份完成开发登录和同意，核对回调 state 后用 S256 兑换令牌。身份工具返回预期成员，撤销后返回 401，重复兑换授权码返回 400。未接入组织身份源、正式证书和真实成员。正式接入前还需要验证账号停用和解除绑定的同步、真实客户端回调及授权撤销。
