// Offline release builder for DSH's format-1 market. Never installs a package,
// executes files from a commit, contacts the Git host or modifies a checkout.
import { execFileSync } from 'node:child_process'
import { mkdir, writeFile } from 'node:fs/promises'
import { join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { pluginProfiles, remoteConfig } from './export-remote.mjs'

const changes = new Map([
  ['0.14.0-dev.1', '新增仅查询组合包，支持固定 Git 提交和独立的模拟站凭据。'],
  ['0.14.0-dev.2', '补充凭据失效、重连及撤销说明，沿用原查询凭据。'],
])
const engines = { dsh: '0.2.2-rc.5' }
const json = value => JSON.stringify(value, null, 2) + '\n'

// Offline host policy. Operators still need to verify actual DNS, TLS and
// ownership before publication. Only isolated rehearsals may use .test.
function checkOrigin(origin, trial) {
  remoteConfig(origin, false, trial)
  const url = new URL(origin)
  if (url.origin !== origin || !/\.[a-z]{2,}$/.test(url.hostname) ||
      /\.(?:local|localdomain|localhost|lan|home|arpa|internal|intranet|corp|private|invalid|example|onion)$/.test(url.hostname) ||
      (!trial && url.hostname.endsWith('.test'))) {
    throw new Error('分发需要可公开访问的 HTTPS 域名，不接受路径、IP 或内部地址。')
  }
}

function checkRepository(url, trial) {
  const match = /^(https:\/\/[a-z0-9.:-]+)(?:\/[a-zA-Z0-9][a-zA-Z0-9._-]*){2,}$/.exec(url)
  if (!match || url.length > 512 || /\.(?:git|tgz|tar\.gz)$/i.test(url)) {
    throw new Error('请使用 https://域名/组织/仓库，不带凭据、.git 后缀或参数。')
  }
  checkOrigin(match[1], trial)
}

async function releaseFiles(origin, version, trial) {
  if (!changes.has(version)) throw new Error('请选择已定义的发行版本 ' + [...changes.keys()].join(' 或 '))
  checkOrigin(origin, trial)
  const { mcp, key, manage } = remoteConfig(origin, false, trial)
  const { bundle, skillId, assets } = (await pluginProfiles())[mcp.config.serverName]
  const title = trial ? 'HenuBCI 模拟站 B · 仅查询' : 'HenuBCI · 仅查询'
  const description = title + ' · 查询课表、共同空闲和任务进度'
  const manifest = {
    name: bundle, version, description, homepage: origin, engines,
    type: 'module', main: './skill.mjs', dsh: { bundle: { patch: './cordis.patch.yml' } },
  }
  const skillPath = 'henubci-remote/SKILL.md'
  const skill = assets[skillPath]
  const end = skill.indexOf('\n## 布置任务')
  if (end < 0 || !skill.includes('\ndescription: ')) throw new Error('无法隔离查询说明。')
  const history = [...changes].slice(0, [...changes.keys()].indexOf(version) + 1).reverse()
  const reconnect = version === '0.14.0-dev.1' ? [] : [
    '个人查询令牌最长 8 小时。到期、网站登录失效或网关重启后，重新登录并生成查询令牌，在原凭据名下替换，重新加载插件后新建会话。',
    '停止使用时先在管理授权页撤销令牌，再卸载插件并删除本地凭据。仅卸载不会撤销授权。', '',
  ]
  return {
    'skill.mjs': assets['skill.mjs'],
    [skillPath]: skill.slice(0, end).replace(/\ndescription: [^\n]+/, '\ndescription: ' + description) +
      '\n此连接只用于查询。任何变更请求均须停止。\n',
    'cordis.patch.yml': json([{ insert: [mcp, { id: skillId, name: bundle }] }]),
    'README.md': [
      '# ' + title, '',
      '此版本适用于 DSH ' + engines.dsh + '。在「插件 → 实验性插件」开启「自定义插件索引」，在「发现」添加 ' + origin + '/dsh/index.json 。',
      '选择 HenuBCI 并核对仓库和提交后安装。更新或回退时在「版本」中选择对应版本。同一站点只启用一种安装方式，勿重复加载 ZIP。', '',
      '在[管理授权](' + manage + ')创建仅查询令牌，只在 DSH 凭据管理器中保存为 `' + key + '`。请勿把令牌粘贴到文件、链接或聊天中。',
      '新建会话问「今天有哪些课？」。' + (trial ? '只用 henubci_trial_b 查询模拟数据。' : '只用 henubci 查询本站数据。'), '',
      ...reconnect,
      '更新记录见 [CHANGELOG.md](CHANGELOG.md)。', '',
    ].join('\n'),
    'CHANGELOG.md': ['# 更新记录', '', ...history.flatMap(([v, text]) => ['## ' + v, '', text, ''])].join('\n'),
    'package.json': json(manifest),
  }
}

export async function pack(origin, directory, version, trial = false) {
  const files = await releaseFiles(origin, version, trial)
  const root = resolve(directory)
  await mkdir(root, { mode: 0o700 })
  await mkdir(join(root, 'henubci-remote'))
  // The manifest comes last, so incomplete output cannot be installed.
  for (const [name, body] of Object.entries(files)) {
    await writeFile(join(root, name), body, { flag: 'wx' })
  }
}

function git(directory, ...args) {
  try {
    return execFileSync('git', ['--no-replace-objects', ...args], {
      cwd: directory, stdio: ['ignore', 'pipe', 'pipe'], timeout: 10000, maxBuffer: 128 * 1024,
      env: { PATH: process.env.PATH, GIT_ALLOW_PROTOCOL: '', GIT_NO_LAZY_FETCH: '1', GIT_TERMINAL_PROMPT: '0' },
    })
  } catch {
    throw new Error('无法读取本地发行仓库，请检查目录和完整提交。')
  }
}

// Verify committed bytes, not files in the working directory. Reject symlinks,
// extra files, modified scripts/permissions and unrecognized release contents.
async function verifyCommit(directory, commit, trial) {
  if (!/^[0-9a-f]{40}$/.test(commit)) throw new Error('必须使用 40 位小写 Git 提交编号。')
  const read = (...args) => git(directory, ...args).toString('utf8').trimEnd()
  if (read('cat-file', '-t', commit) !== 'commit') throw new Error('目标必须是 Git 提交。')
  const publishTimestamp = Number(read('log', '-1', '--no-show-signature', '--format=%ct', commit, '--'))
  if (!Number.isInteger(publishTimestamp) || publishTimestamp < 0 || publishTimestamp >= 1e11) {
    throw new Error('Git 提交时间无效。')
  }
  const blob = name => git(directory, 'cat-file', 'blob', commit + ':' + name)
  let manifest
  try { manifest = JSON.parse(blob('package.json')) } catch { throw new Error('发行包缺少有效的根清单。') }
  const { homepage, version } = manifest ?? {}
  const files = await releaseFiles(homepage, version, trial)
  const tree = read('ls-tree', '--full-tree', '-rt', '-z', commit).split('\0').slice(0, -1)
  const expected = new Set(Object.keys(files))
  if (tree.length !== expected.size + 1) throw new Error('发行提交包含多余或缺失的文件。')
  for (const row of tree) {
    if (/^040000 tree [0-9a-f]{40}\thenubci-remote$/.test(row)) continue
    const name = /^100644 blob [0-9a-f]{40}\t(.+)$/.exec(row)?.[1]
    if (!expected.delete(name) || !blob(name).equals(Buffer.from(files[name]))) {
      throw new Error('发行提交与指定站点、环境和版本的只读包不一致。')
    }
  }
  if (expected.size) throw new Error('发行提交缺少文件。')
  return { manifest, publishTimestamp }
}

export async function buildIndex(directory, url, destination, commits, trial = false) {
  checkRepository(url, trial)
  if (!Array.isArray(commits) || !commits.length || commits.length > changes.size) {
    throw new Error('请为每个版本提供一个固定的 Git 提交。')
  }
  if (git(directory, 'rev-parse', '--show-prefix').toString().trim()) throw new Error('请指定独立发行仓库的根目录。')
  const versions = []
  let plugin
  for (const commit of commits) {
    const { manifest, publishTimestamp } = await verifyCommit(directory, commit, trial)
    const { name, homepage, description, version } = manifest
    plugin ??= { name, title: trial ? 'HenuBCI 模拟站 B · 仅查询' : 'HenuBCI · 仅查询',
      description, homepage, repository: { url }, versions }
    if (homepage !== plugin.homepage || name !== plugin.name) throw new Error('不能混用不同站点或环境的发行包。')
    if (versions.some(item => item.version === version)) throw new Error('同一版本只能对应一个提交。')
    versions.push({ version, publishTimestamp, engines, source: { type: 'git', url, commit } })
  }
  const order = [...changes.keys()]
  versions.sort((a, b) => order.indexOf(b.version) - order.indexOf(a.version))
  const index = { format: 1, title: 'HenuBCI 实验室插件', plugins: [plugin] }
  await writeFile(destination, json(index), { flag: 'wx' })
  return index
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  const [command, ...args] = process.argv.slice(2)
  const trial = args.at(-1) === '--trial'
  if (trial) args.pop()
  try {
    if (!args.some(arg => arg.startsWith('-')) && command === 'pack' && args.length === 3) {
      await pack(...args, trial)
      console.log('已生成 DSH 仅查询发行包。')
    } else if (!args.some(arg => arg.startsWith('-')) && command === 'index' && args.length >= 4) {
      const [directory, url, destination, ...commits] = args
      await buildIndex(directory, url, destination, commits, trial)
      console.log('已核对本地提交并写入 DSH 索引。未验证远端仓库或发布。')
    } else {
      throw new Error('用法  market.mjs pack <HTTPS站点> <新目录> <版本> [--trial]\n或  market.mjs index <发行仓库> <HTTPS仓库URL> <新索引文件> <提交> [其他提交...] [--trial]')
    }
  } catch (error) {
    console.error(error.code ? '写入失败，请检查输出路径是否可写且尚不存在。' : error.message)
    process.exitCode = 1
  }
}
