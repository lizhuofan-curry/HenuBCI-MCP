# 在 Claude 手机端查询和布置任务

## 首次连接

1. 在 Claude 网页版打开连接器设置，选择添加自定义连接器。组织账号可能需要管理员先添加。填写自己站点的完整地址，如 `https://lab.example.org/ai/mcp`。不要填写浏览器任务页地址。
2. 选择 OAuth 和 Claude 的 OAuth 客户端（CIMD）。若界面要求手填，可选自己的 OAuth 客户端，公开客户端 ID 填 `henubci-claude`，密钥留空。服务未启用动态注册。
3. 点击连接，在自己的 HenuBCI 域名下登录。核对成员姓名、分享范围，确认允许后返回 Claude。请勿把网站密码、Cookie、授权码或访问令牌粘贴到聊天中。
4. 用同一个 Claude 账号打开手机应用，在对话的连接器菜单中启用 HenuBCI。先试一次查询，再用预览测试。若组织限制自定义连接器，请联系组织管理员。

[Claude 自定义连接器说明](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp) · [移动端使用说明](https://support.claude.com/en/articles/11176164-use-connectors-to-extend-claude-s-capabilities)

## 对话示例

> 查询我的待交、未来 24 小时内到期和待我验收的任务，查完所有页，按北京时间排序。标明到期项与待交项的重叠。

> 请给张三布置“核对周报数据”，要求对照原表逐项检查并提交差异清单，明晚 8 点北京时间截止。只生成预览，把确认链接和操作编号给我。

示例人名请替换为真实执行人的完整姓名。一次支持 1 至 8 个指定成员，各自提交。重名时到网站核对。附件、小组、验收和批量修改仍在网站办理。

| 工具 | 限制 |
| --- | --- |
| get_my_task_summary | 仅本人三类任务的摘要，每页 20 项，用 nextOffset 翻页 |
| find_executor | 完整姓名精确匹配，最多 10 个结果，仅姓名和编号 |
| prepare_task | 生成网站预览，预览约 10 分钟有效，不发送任务 |
| get_task_receipt | 只查本次授权发起的操作。pending 待确认，declined 已拒绝，expired 已过期，done 已发布 |

### 如何发布

复制 Claude 返回的本站 `/mcp/confirm/…` 链接，用**另一个浏览器或无痕窗口**单独登录同一成员账号后打开。请保留原授权会话。网站拒绝使用原会话确认，也拒绝其他成员代办。核对标题、要求、人员、时间和通知范围，再选择确认或拒绝。返回原对话说“查询刚才的操作回执，告诉我任务编号”。只有 done 和任务编号才能证明发布成功。遇到超时先查询回执，避免重复预览。不要让 AI 访问确认链接。

### 断开和隐私

Claude 会接收工具返回的任务标题、状态、截止时间及匹配到的姓名和编号。只在有权分享这些数据时授权。网站登录会话仅由本站连接器进程在内存中临时持有，用于向固定内网网站重新验证权限，不发给 Claude。每次成功换码替换同一成员的旧授权，访问令牌最长 10 分钟，轮换刷新，授权最多 8 小时。服务重启、原网站会话退出或成员停用后需要重新连接。

在同站 `/ai/oauth/manage` 登录并撤销，可停止该成员新的工具请求。在 Claude 端也可断开连接。撤销不会删除已返回给 Claude 的数据，也不会自动取消网站上未确认的预览。可在确认页拒绝，或等待过期。

## 运维

与网页只读入口并行部署，复用同一份镜像的不同启动命令。要求网站支持成员工作台、实名目录、Better Auth 和带独立确认的 MCP 任务预览接口。不要将数据库、网站签名密钥或本机登录目录挂给本服务。

```sh
uv sync --locked --python 3.12
.venv/bin/python -m unittest -v mobile.test_claude mobile.test_app
bash mobile/build.sh henubci-claude:trial
docker run -d --network lab_internal --name henubci-claude-mcp \
  --restart unless-stopped --read-only --tmpfs /tmp:rw,nosuid,noexec,size=12m \
  --cap-drop ALL --security-opt no-new-privileges --memory 144m --cpus 0.7 \
  -e PUBLIC_HOST=lab.example.org henubci-claude:trial \
  python -m uvicorn mobile.claude:factory --factory --host 0.0.0.0 --port 8080 \
  --no-access-log --no-proxy-headers --limit-concurrency 24 --log-level warning
```

使用独立单进程和受信内网，保持网站原 Host，外部仅 HTTPS。不要记录请求参数、身份头或正文。仅在站点没有其他授权服务占用元数据路由时使用此配置。在 Caddy 站点兜底路由前加入以下精确路径，验证后热加载。不要覆盖 `/mcp` 和 `/mcp/confirm/*`。

```caddyfile
@claude_mcp path /ai/mcp /ai/oauth/authorize /ai/oauth/consent /ai/oauth/manage /ai/oauth/token /ai/oauth/revoke /.well-known/oauth-protected-resource /.well-known/oauth-protected-resource/ai/mcp /.well-known/oauth-authorization-server
handle @claude_mcp {
    request_body {
        max_size 32KB
    }
    reverse_proxy henubci-claude-mcp:8080
}
```

服务固定允许 Claude 的公开客户端标识和精确回调，不抓取任意客户端 URL。采用授权码、PKCE S256、一次性同意表单、不透明令牌和刷新令牌重用检测。单一资源为本站 /ai/mcp，显式传入不同资源时拒绝。权限 tasks:assist 包含上述四项工具，未授予独立发布能力。内存中的授权不跨进程共享。若要横向扩容，应先改用支持原子消费、轮换和撤销的共享授权服务。

上线后检查匿名请求返回 401 及 Bearer 元数据地址，发现文档指向本站，错误回调和无效换码返回 400。用隔离网站和模拟成员测试实际发布，在正式环境只做经本人批准的业务操作。回滚时仅撤掉上述规则，验证原站和手机页后再停用独立容器。
