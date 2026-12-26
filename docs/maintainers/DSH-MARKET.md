# DSH 仅查询插件与实验室索引

[文档总索引](../README.md) · [成员安装、重连与卸载](../clients/CONNECT.md#dsh-凭据设置) · [隔离接入检查表](REMOTE-DEPLOY.md)

本地开发版。实验室索引、Git 分发仓库、网站和网关分别验收。以下示例都在隔离环境执行，地址是占位符，生成文件不会发布到网上。

## 版本与更新记录

| MCP 开发版 | DSH 插件 | 变化 |
| --- | --- | --- |
| `0.14.0.dev1` | `0.14.0-dev.1` | 受信隔离域名可使用单独的服务名、插件、Skill 与凭据。索引演练以此版本作为首个只读包。 |
| `0.14.0.dev2` | `0.14.0-dev.2` | 新增离线打包和索引工具，可生成上述两个只读版本。新版补充令牌失效、重连和撤销说明，沿用查询凭据名称。 |

- 索引格式为 1，两个插件版本的 `engines.dsh` 均限定为 `0.2.2-rc.5`。兼容范围外保留按站点导出 ZIP 的途径，安装前另核对客户端能力。
- 索引仅提供查询。完整的对话布置功能需要单独生成的插件、网站开关和本人短时授权。查询包使用 `x-henubci-access: read`，凭据只引用 DSH 凭据管理器，使用者应单独申请只读令牌。
- 保留网站 MCP Contract v1.0 和稳定版 v0.13.0。开发包不进入稳定升级、PyPI 或 MCP Registry 渠道。`HenuBCI-DSH-v*.zip` 是维护者适配器源码包，成员使用接入页的本站插件或索引。

## 在本地生成并核对两个版本

在 MCP 仓库根目录运行，需 Node.js 22.18 或更高版本及 Git。示例使用专用的受信 HTTPS 测试域名，网站设置 `MCP_CONNECT_TRIAL=1`。换成实际隔离域名后，按需替换示例发行仓库地址。只在新的临时目录内制作演练提交，命令不会改动 MCP 或网站的 Git 历史。

```sh
set -eu
out=$(mktemp -d)
site=https://trial.henubci.test
repo=https://git.henubci.test/lab/dsh
tool=adapters/dsh/market.mjs
node "$tool" pack "$site" "$out/release" 0.14.0-dev.1 --trial
node "$tool" pack "$site" "$out/next" 0.14.0-dev.2 --trial
git -C "$out/release" init -q
record_package() {
  git -C "$out/release" add -- package.json cordis.patch.yml skill.mjs henubci-remote/SKILL.md README.md CHANGELOG.md
  git -C "$out/release" -c user.name=Fixture -c user.email=fixture@example.org commit -qm "$1"
}
record_package dev1
first=$(git -C "$out/release" rev-parse HEAD)
cp -R "$out/next/." "$out/release/"
record_package dev2
second=$(git -C "$out/release" rev-parse HEAD)
node "$tool" index "$out/release" "$repo" "$out/index.json" "$second" "$first" --trial
printf '演练目录 %s\n' "$out"
```

演练提交只在本地可用，不能直接作为线上安装目标。实际分发前需单独获准，确认独立发行仓库的 HTTPS 地址和提交可访问，再用对应完整提交编号生成索引。仓库地址不带 `.git`、查询参数或凭据。禁止用分支或短编号代替提交。

生成器核对每个提交的文件名、权限和内容，只接受上列六个文件。索引、环境配置及其他文件均放在发行仓库外。它不验证远端是否存在该提交，也不解析域名归属或检查证书。对外分享前还需确认站点和仓库可公开披露，无内部地址或个人信息。

## 网站接入与回退

1. 在隔离站启用接入中心，配置 `MCP_DSH_INDEX_REPOSITORY` 为索引中的 HTTPS 仓库地址。在同源 `/dsh/index.json` 提供独立静态文件，直接返回 200 和 `application/json`，不重定向，正文不超过 32 KiB。
2. 在接入中心选 DSH 的「仅查询」，核对包名、版本、完整提交和站点。测试包名为 `henubci-dsh-remote-trial-b`，服务名为 `henubci_trial_b`，Skill 名为 `henubci-trial-b-remote`。若内容或来源不符，停用该索引，检查站点、生成器和仓库。未配置索引时仍可使用本站 ZIP。
3. 用空白 DSH 配置和模拟账号，按[成员说明](../clients/CONNECT.md#dsh-凭据设置)分别验证发现、安装、本人授权、查课、升级、回退、撤销和卸载。每次切换均重载并核对课表。撤销后再次查询应被拒绝，卸载后检查服务及 Skill 已移除。
4. 需要撤回时，先清空网站上该索引的仓库设置，移除对应静态索引。已安装者另行停用、撤销或切回验证过的旧版本。保留既有常规连接和独立的网关查询能力。

仅运行离线测试时可用 `node --test adapters/dsh/test-market.mjs adapters/dsh/test-remote.mjs`。如已安装受信 DSH，可用环境变量 `HENUBCI_TEST_DSH_CLI` 指定其可执行文件绝对路径，额外检查原生索引解析及插件合并。记录结果时区分静态检查、隔离实装、真人首次接入和公开收录。
