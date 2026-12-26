import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdir, mkdtemp, readFile, readdir, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import test from 'node:test'
import { exportRemote, remoteConfig } from './export-remote.mjs'
import { syncRemote } from './sync-remote.mjs'

const site = 'https://lab-test.example.org:3143'
const credential = 'HENUBCI_LAB_DASH_TEST_DOT_EXAMPLE_DOT_ORG_PORT_3143'

async function sandbox(t) {
  const root = await mkdtemp(join(tmpdir(), 'henubci-remote-'))
  t.after(() => rm(root, { recursive: true, force: true }))
  return root
}

test('URL is always the exact HTTPS site, with no userinfo, query, token or path traversal', () => {
  for (const addr of [site, site + '/', site + '/connect/mcp']) {
    const { mcp, manage, key } = remoteConfig(addr)
    assert.equal(mcp.config.url, site + '/connect/mcp')
    assert.equal(manage, site + '/connect/oauth/manage')
    assert.equal(key, credential)
  }
  for (const addr of [undefined, 3, 'http://example.org', 'https://someone:password@example.org',
    'https://a..b', 'https://0x7f.0.0.1', 'https://a:0', 'https://invalid:65536',
    site + '/foo/../connect/mcp', site + '?key=test', site + '/#x', site + '\\@x',
    site + '\nAuthorization: value', site + '/api', site + '/connect/mcp?token=x']) {
    assert.throws(() => remoteConfig(addr))
  }
  assert.throws(() => remoteConfig(site, 'false'))
  assert.throws(() => remoteConfig(site, false, 'false'))
})

test('read-only is the default and chat uses a separate credential reference', () => {
  for (const mode of [undefined, true]) {
    const { mcp, key } = remoteConfig(site, mode)
    assert.equal(mcp.name, '@deepseek-ai/dsh-mcp-client')
    assert.equal(mcp.config.transport, 'streamable-http')
    assert.equal(mcp.config.expandTemplates, true)
    assert.equal(key, credential + (mode ? '_CHAT' : ''))
    assert.equal(mcp.config.headers.Authorization, 'Bearer ${credential:' + key + '}')
    assert.equal(mcp.config.headers['x-henubci-access'], mode ? undefined : 'read')
    assert.equal(mcp.config.reconnect.enabled, false)
    assert.equal(mcp.config.command, undefined)
  }
})

test('only localhost and loopback IPv4 implicitly use the isolated trial service', () => {
  for (const host of ['localhost', '127.0.0.1', '127.42.10.4', '127.255.255.255',
    '127.0.0.1.example.org', 'localhost.example.org', '128.0.0.1']) {
    const local = host === 'localhost' || (host.startsWith('127.') && !host.endsWith('.org'))
    const expected = local ? 'henubci_trial_b' : 'henubci'
    const origin = 'https://' + host + ':35443'
    for (const chat of [false, true]) {
      const { mcp, key } = remoteConfig(origin + '/connect/mcp', chat)
      assert.equal(mcp.config.serverName, expected)
      assert.equal(mcp.id, 'mcp-' + expected)
      assert.equal(mcp.config.url, origin + '/connect/mcp')
      assert.equal(key.endsWith('_CHAT'), chat)
      assert.equal(mcp.config.headers['x-henubci-access'], chat ? undefined : 'read')
      if (local) assert.deepEqual(remoteConfig(origin, chat, true), remoteConfig(origin, chat))
    }
  }
})

test('explicit trial CLI isolates credentials, Skill and bundle on the same HTTPS site', async t => {
  const root = await sandbox(t)
  const script = fileURLToPath(new URL('./export-remote.mjs', import.meta.url))
  const run = (dir, ...flags) => spawnSync(process.execPath, [script, site, dir, ...flags], { encoding: 'utf8' })
  const keys = new Set()
  for (const chat of [false, true]) {
    const dir = join(root, chat ? 'chat' : 'read')
    const result = run(dir, '--trial', ...(chat ? ['--chat'] : []))
    assert.equal(result.status, 0, result.stderr)
    const read = path => readFile(join(dir, path), 'utf8')
    const { mcp, key } = remoteConfig(site, chat, true)
    assert.equal(key, credential + '_TRIAL_B' + (chat ? '_CHAT' : ''))
    keys.add(key).add(remoteConfig(site, chat).key)
    assert.equal(mcp.config.serverName, 'henubci_trial_b')
    assert.equal(mcp.id, 'mcp-henubci_trial_b')
    assert.equal(mcp.config.url, site + '/connect/mcp')
    const [{ insert }] = JSON.parse(await read('cordis.patch.yml'))
    assert.deepEqual(insert, [mcp, { id: 'henubci-trial-b-remote-skill', name: 'henubci-dsh-remote-trial-b' }])
    assert.equal(JSON.parse(await read('package.json')).name, insert[1].name)
    assert.match(await read('henubci-remote/SKILL.md'), /隔离模拟站/)
    assert.ok((await read('README.md')).includes(key))
  }
  assert.equal(keys.size, 4)
  for (const flags of [['--trial', '--trial'], ['--chat', '--chat'], ['--production']]) {
    assert.equal(run(join(root, 'invalid'), ...flags).status, 1)
  }
  assert.deepEqual((await readdir(root)).sort(), ['chat', 'read'])
})

for (const chat of [false, true]) {
  test('DSH bundle, plain patch and embedded Skill are self-contained in ' + (chat ? 'chat' : 'read'), async t => {
    const dir = join(await sandbox(t), 'remote')
    const { patch, key } = await exportRemote(site, dir, chat)
    const read = file => readFile(join(dir, file), 'utf8')
    const manifest = JSON.parse(await read('package.json'))
    assert.equal(manifest.name, 'henubci-dsh-remote')
    assert.equal(manifest.dsh.bundle.patch, './cordis.patch.yml')
    assert.equal(manifest.scripts, undefined)
    assert.equal(manifest.dependencies, undefined)
    const [{ insert }] = JSON.parse(await read(manifest.dsh.bundle.patch))
    assert.equal(insert.length, 2)
    assert.equal(insert[1].name, manifest.name)
    assert.equal(insert[1].id, 'henubci-remote-skill')
    assert.deepEqual(insert[0], remoteConfig(site, chat).mcp)
    assert.deepEqual(JSON.parse(await read(patch)), [{ insert: [insert[0]] }])
    assert.equal(patch, chat ? 'henubci-chat.patch.yml' : 'henubci-read.patch.yml')
    assert.ok((await read('README.md')).includes(key))
    const { apply, inject } = await import(pathToFileURL(join(dir, manifest.main)))
    assert.deepEqual(inject, ['skills'])
    let loaded
    apply({ skills: { register: skill => { loaded = skill } } })
    assert.equal(loaded.name, 'henubci-remote')
    assert.match(loaded.content, /仅使用当前会话的 henubci 连接/)
    assert.doesNotMatch(loaded.content, /henubci_trial_b/)
    assert.match(loaded.content, /chatExecution=true/)
    assert.match(loaded.content, /确认.*拒绝.*暂缓/)
    assert.match(loaded.content, /get_operation_status/)
    assert.match(loaded.content, /公告允许无人预先加入/)
    assert.match(loaded.content, /结果未知时不能断言未发布/)
    assert.doesNotMatch(loaded.content, /demo_inline|henubci_inline|form_cancelled/)
    const files = await readdir(dir, { recursive: true, withFileTypes: true })
    for (const file of files.filter(f => f.isFile())) {
      const text = await readFile(join(file.parentPath, file.name), 'utf8')
      assert.doesNotMatch(text, /stdio|henubci-mcp|\/Users\/|Bearer [\w-]{10,}/)
    }
    await assert.rejects(exportRemote(site, dir, !chat), { code: 'EEXIST' })
  })

  test('trial bundle registers a dedicated Skill and patch in ' + (chat ? 'chat' : 'read'), async t => {
    const dir = join(await sandbox(t), 'trial')
    const origin = chat ? 'https://localhost:35443' : 'https://127.0.0.1:35443'
    const { patch, key } = await exportRemote(origin, dir, chat)
    const read = file => readFile(join(dir, file), 'utf8')
    const manifest = JSON.parse(await read('package.json'))
    assert.equal(manifest.name, 'henubci-dsh-remote-trial-b')
    const [{ insert }] = JSON.parse(await read(manifest.dsh.bundle.patch))
    assert.equal(insert.length, 2)
    assert.deepEqual(insert[0], remoteConfig(origin, chat).mcp)
    assert.deepEqual(JSON.parse(await read(patch)), [{ insert: [insert[0]] }])
    const runtime = await import(pathToFileURL(join(dir, manifest.main)))
    assert.equal(runtime.name, 'henubci-trial-b-remote-skill')
    assert.deepEqual(insert[1], { id: runtime.name, name: manifest.name })
    let loaded
    runtime.apply({ skills: { register: skill => { loaded = skill } } })
    assert.equal(loaded.name, 'henubci-trial-b-remote')
    assert.match(loaded.content, /仅使用当前会话的 henubci_trial_b 连接/)
    assert.match(loaded.content, /模拟数据.*禁止使用正式连接/)
    assert.doesNotMatch(loaded.content, /\bhenubci\b|不能改用本机服务或模拟结果/)
    assert.match(loaded.content, /chatExecution=true/)
    const instructions = await read('README.md')
    assert.ok(instructions.includes(key))
    assert.match(instructions, /henubci_trial_b.*保留正式连接/)
    assert.doesNotMatch(instructions, /停用旧连接/)
  })
}

// Optional native smoke. The argument is the absolute CLI executable, never
// a profile. No boot, live clients, user settings, credentials or network.
test('isolated DSH CLI imports the local bundle and composes its profile', {
  skip: !process.env.HENUBCI_TEST_DSH_CLI,
}, async t => {
  const home = await sandbox(t)
  const cli = resolve(process.env.HENUBCI_TEST_DSH_CLI)
  const run = (...args) => {
    const result = spawnSync(cli, args, {
      cwd: home, encoding: 'utf8', timeout: 30000, maxBuffer: 32 * 1024 * 1024,
      env: { HOME: home, DSH_HOME: join(home, 'dsh'), PATH: process.env.PATH,
        npm_config_offline: 'true', CI: '1', DSH_NO_UPDATE_NOTIFIER: '1' },
    })
    assert.equal(result.status, 0, result.stderr)
    return result.stdout
  }
  const directory = join(home, 'native')
  await exportRemote(site, directory)
  const profile = ['--profile', 'headless']
  assert.doesNotMatch(run(...profile, '--dump-config'), /mcp-henubci/)
  run('plugin', ...profile, 'add', 'link:' + directory)
  const config = run(...profile, '--dump-config')
  assert.match(config, /mcp-henubci/)
  assert.match(config, /henubci-remote-skill/)
  assert.match(config, /x-henubci-access: read/)
  assert.ok(config.includes(credential))
  assert.match(run(...profile, '--dump-config-schema'), /henubci-dsh-remote/)
  const trial = join(home, 'trial')
  await exportRemote('https://127.0.0.1:35443', trial, true)
  run('plugin', ...profile, 'add', 'link:' + trial)
  const combined = run(...profile, '--dump-config')
  assert.match(combined, /serverName: henubci\s/)
  assert.match(combined, /serverName: henubci_trial_b\s/)
  assert.match(combined, /henubci-remote-skill/)
  assert.match(combined, /henubci-trial-b-remote-skill/)
  assert.ok(combined.includes(credential))
  assert.match(combined, /HENUBCI_127_DOT_0_DOT_0_DOT_1_PORT_35443_CHAT/)
})


test('DSH sync detects drift, repairs generated assets and preserves hand-written files', async t => {
  const web = await sandbox(t)
  const lib = join(web, 'src/lib')
  const target = join(lib, 'dsh-assets.generated.ts')
  await mkdir(lib, { recursive: true })
  await writeFile(join(lib, 'dsh-plugin.ts'), '// dshPluginFiles')
  await assert.rejects(syncRemote(web, '--check'), /缺失或已过期/)
  await syncRemote(web, '--write')
  const first = await readFile(target, 'utf8')
  for (const name of ['skill.mjs', 'henubci-remote/SKILL.md']) {
    const asset = await readFile(new URL('./remote/' + name, import.meta.url), 'utf8')
    assert.ok(first.includes(JSON.stringify(asset)))
  }
  const stale = first + '// drift'
  await writeFile(target, stale)
  await assert.rejects(syncRemote(web, '--check'), /缺失或已过期/)
  assert.equal(await readFile(target, 'utf8'), stale)
  await syncRemote(web, '--write')
  assert.equal(await readFile(target, 'utf8'), first)
  await writeFile(target, '// manual')
  await assert.rejects(syncRemote(web, '--write'), /未覆盖/)
  assert.equal(await readFile(target, 'utf8'), '// manual')
})
