# 手机浏览器查我的任务

在已部署的站点打开 `https://lab.example.org/my-tasks`，域名换成自己的站点。点击「登录 HenuBCI」，使用原网站成员账号。登录后返回任务页。若停在工作台，在同一浏览器重新打开任务页。可以把入口添加到手机主屏幕。使用公共设备时，请到工作台退出账号。

| 分类 | 内容 |
| --- | --- |
| 待交 | 本人参与且尚未提交或被退回的当前轮次，包括逾期项 |
| 24 小时内 | 待交中尚未过期且将在未来 24 小时内截止的项 |
| 待验收 | 本人发布的任务中等待验收的提交，同一任务可能有多份 |

每页 20 条，时间按北京时间显示。切到后台会清空页面数据，返回时重新查询。网络错误或上游异常会提示重试。需要提交、验收或修改时请在原网站操作。

## 访问边界

页面本身是无数据的 HTML，内置的 MCP 客户端向同站 `POST /mcp` 发送初始化和工具请求。FastMCP 使用无状态 Streamable HTTP 和 JSON 响应。只提供 `get_my_task_summary(section, offset)`。仅允许 todo、due、review，offset 为 0 至 10000 的整数，下一页使用返回的 nextOffset。

服务只允许配置的 HTTPS 站点发起请求，每次仅向固定内网网站的 `GET /api/my/workbench` 转交当前请求的成员会话 Cookie，由网站鉴别成员和状态。协议工具只收到筛选后的数据，不接收学号、凭据、文件或服务器地址。容器没有数据库配置，无需本机控制中心。不要将此入口填入第三方 AI 客户端或导出 Cookie。Claude 的 [OAuth 服务](CLAUDE.md) 使用单独的 /ai/mcp 和独立容器。

## 部署

前提是可信内网中已有名为 app 的 HenuBCI 网站，监听 3000，使用 HTTPS 会话 `__Secure-better-auth.session_token`，支持上述工作台、成员登录及本站 next 回跳。仅将受信服务加入这一网络。不要将 8080 映射到宿主机。以下使用示例域名和网络名。

在仓库根目录执行。需要 uv 和 Docker，目标为 Linux amd64，运行依赖按 Python 3.12 的 wheel 哈希固定。升级依赖时与根目录 uv.lock 一起核验。可通过 WHEELHOUSE 指定本地 wheel 目录。

```sh
uv sync --locked --python 3.12
.venv/bin/python -m unittest -v mobile.test_app
bash mobile/build.sh henubci-mobile:trial
docker run -d --name henubci-mobile-mcp --network lab_internal \
  --restart unless-stopped --read-only --tmpfs /tmp:rw,nosuid,noexec,size=12m \
  --cap-drop ALL --security-opt no-new-privileges --memory 160m --cpus 0.7 \
  -e PUBLIC_HOST=lab.example.org henubci-mobile:trial
```

跨机器部署可使用 docker save、校验 SHA-256 后 docker load。先备份站点配置，在现有 Caddy HTTPS 站点的兜底 handle 之前加入以下内容。保持原 Host，关闭请求体和敏感头日志。只匹配两个精确路径，保留网站原有的确认、附件和登录路由。

```caddyfile
@mobile_mcp path /my-tasks /mcp
handle @mobile_mcp {
    request_body {
        max_size 16KB
    }
    reverse_proxy henubci-mobile-mcp:8080
}
```

用 caddy validate 验证后热加载。检查原网站健康和登录页面，打开手机入口。以下请求未登录应返回 401，换成其他 Origin 应返回 403。

```sh
curl -i https://lab.example.org/mcp -H 'Origin: https://lab.example.org' \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

使用两个隔离测试账号对照工作台的三类结果，检查分页、停用和退出后的拒绝访问。仓库单测使用模拟上游，无法代替站点联调。回滚时先撤掉新增路由并验证、热加载，确认网站正常后再停止独立容器。没有数据库迁移。本目录单独部署，不随桌面包或市场更新自动上线。
