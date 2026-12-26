// Offline maintainer utility. The exported bundle needs only DSH's own
// credential provider, MCP client, and skill registry. No local MCP server.
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

export const bundle = 'henubci-dsh-remote'
export const version = '0.14.0-rc.2'
export const assets = Object.freeze(['skill.mjs', 'henubci-remote/SKILL.md'])
const line = value => JSON.stringify(value, null, 2) + '\n'

// The standalone export and the website share these exact package identities
// and instructions. Keep the skills separate even in the same DSH profile.
export async function pluginProfiles() {
  const files = {}
  for (const path of assets) files[path] = await readFile(new URL('./remote/' + path, import.meta.url), 'utf8')
  const skill = files['henubci-remote/SKILL.md']
  const start = skill.indexOf('## 查询')
  if (start < 0) throw new Error('找不到 DSH Skill 的查询说明。')
  function trialProfile(id) {
    const label = id.toUpperCase()
    const service = 'henubci_trial_' + id
    const trial = [
      '---',
      `name: henubci-trial-${id}-remote`,
      `description: 仅用于 HenuBCI 隔离模拟站 ${label} 的课表和任务测试。不能用于正式业务。`,
      '---', '',
      `# HenuBCI 模拟站 ${label}`, '',
      `仅使用当前会话的 ${service} 连接。每次回答都注明「模拟数据」，所有决定仅限测试站。禁止使用正式连接或其他服务。`,
      '工具缺失、连接中断或授权过期时立即停止，说明缺口并让用户检查测试站授权。不要代开网页、代填、读取或索要凭据。', '',
      skill.slice(start),
    ].join('\n')
    return {
      bundle: bundle + '-trial-' + id, skillId: 'henubci-trial-' + id + '-remote-skill',
      assets: { ...files, 'henubci-remote/SKILL.md': trial },
      install: '3. 在 DSH 测试配置中添加解压后的本目录，保留目录位置。仅用 ' + service + ' 查询和操作模拟数据，保留正式连接。同名测试连接指向其他地址时请停止。',
    }
  }
  return {
    henubci: {
      bundle, skillId: 'henubci-remote-skill', assets: files,
      install: '3. 在支持本地目录的 DSH 插件管理器中添加解压后的本目录，保留目录位置。只加载一个 HenuBCI 实例。若已加载旧连接，请先停用旧连接。',
    },
    henubci_trial_b: trialProfile('b'),
    henubci_trial_rc2: trialProfile('rc2'),
  }
}

export function remoteConfig(address, chat = false, trial = false) {
  if (typeof trial !== 'boolean' || typeof chat !== 'boolean' || typeof address !== 'string' ||
      !/^https:\/\/[a-z0-9.-]+(?::[1-9]\d{0,4})?(?:\/connect\/mcp|\/)?$/.test(address)) {
    throw new Error('请输入可信 HTTPS 站点地址，不含账号、令牌、参数或其他路径。')
  }
  let site
  try { site = new URL(address) } catch { throw new Error('站点地址无效。') }
  if (address.split('/')[2] !== site.host || site.hostname.length > 253 ||
      !site.hostname.split('.').every(label => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label))) {
    throw new Error('请使用标准主机名，并省略默认端口。')
  }
  const loopback = site.hostname === 'localhost' || /^127(?:\.\d+){3}$/.test(site.hostname)
  // Existing loopback registrations were always trials. Preserve their keys.
  const key = 'HENUBCI_' + site.host.toUpperCase().replace(/[^A-Z0-9]/g,
    c => c === '.' ? '_DOT_' : c === '-' ? '_DASH_' : '_PORT_') +
    (trial && !loopback ? '_TRIAL_B' : '') + (chat ? '_CHAT' : '')
  const headers = { Authorization: 'Bearer ${credential:' + key + '}' }
  if (!chat) headers['x-henubci-access'] = 'read'
  const serverName = site.host === '127.0.0.1:36443' ? 'henubci_trial_rc2'
    : loopback || trial ? 'henubci_trial_b' : 'henubci'
  const mcp = {
    id: 'mcp-' + serverName,
    name: '@deepseek-ai/dsh-mcp-client',
    config: {
      serverName, transport: 'streamable-http', url: site.origin + '/connect/mcp',
      toolCallTimeoutMs: 200000, startupTimeoutMs: 200000, reconnect: { enabled: false },
      expandTemplates: true, headers,
    },
  }
  return { key, mcp, manage: site.origin + '/connect/oauth/manage' }
}

export async function exportRemote(address, directory, chat = false, trial = false) {
  const { key, mcp, manage } = remoteConfig(address, chat, trial)
  const profile = (await pluginProfiles())[mcp.config.serverName]
  const patch = 'henubci-' + (chat ? 'chat' : 'read') + '.patch.yml'
  const mode = chat ? '业务查询和对话布置 · 最长 15 分钟' : '仅查询'
  const manifest = {
    name: profile.bundle, version, private: true,
    description: 'HenuBCI 远程助手 · ' + mode + ' · ' + new URL(address).host,
    type: 'module', main: './skill.mjs',
    dsh: { bundle: { patch: './cordis.patch.yml' } },
  }
  const root = resolve(directory)
  await mkdir(root, { mode: 0o700 })
  await mkdir(join(root, 'henubci-remote'))
  const write = (file, body) => writeFile(join(root, file), body, { flag: 'wx' })
  for (const [path, body] of Object.entries(profile.assets)) await write(path, body)
  // JSON is a YAML subset. Do not generate executable YAML expressions.
  await write(patch, line([{ insert: [mcp] }]))
  await write('cordis.patch.yml', line([{ insert: [mcp, { id: profile.skillId, name: profile.bundle }] }]))
  await write('README.md', [
    '# HenuBCI 远程助手 · ' + mode, '',
    '1. 核对站点 ' + new URL(address).origin + '。从 [管理授权](' + manage + ') 创建「' + mode + '」个人访问令牌。',
    '2. 只在 DSH 凭据管理器中保存令牌，凭据名称为 **' + key + '**。请勿把令牌粘贴到文件、链接或聊天中。',
    profile.install,
    '4. 新会话中问「今天有哪些课？」。停用后可回管理授权页撤销令牌。',
    chat ? '⚠️ 此授权可让受信任的客户端代为发布。网站无法独立核实是否本人回复。核对摘要后单独回复「确认」「拒绝」或「暂缓」。'
      : '🔎 仅查询，无法发布任务。', '',
    '需要临时测试时可单独用 ' + patch + ' 作为 DSH 的 --patch 文件。它不会加载插件内的 Skill。两种方式任选其一。',
    '',
  ].join('\n'))
  // Write the manifest last. A partial export is never an installable bundle.
  await write('package.json', line(manifest))
  return { key, patch }
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  const [address, directory, ...flags] = process.argv.slice(2)
  try {
    if (!address || !directory || new Set(flags).size !== flags.length ||
        flags.some(flag => !['--chat', '--trial'].includes(flag))) {
      throw new Error('用法  node export-remote.mjs <可信 HTTPS 站点> <新目录> [--trial] [--chat]')
    }
    const { key } = await exportRemote(address, directory, flags.includes('--chat'), flags.includes('--trial'))
    console.log('✅ 已导出 DSH 远程插件。仅在 DSH 凭据管理器中设置 ' + key)
  } catch (error) {
    console.error(error.code ? '导出失败，请指定可写且尚不存在的目录。' : error.message)
    process.exitCode = 1
  }
}
