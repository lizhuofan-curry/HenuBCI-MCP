import assert from 'node:assert/strict'
import { execFileSync, spawnSync } from 'node:child_process'
import { chmod, cp, mkdtemp, readFile, readdir, realpath, rm, writeFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { remoteConfig } from './export-remote.mjs'
import { buildIndex, pack } from './market.mjs'

const site = 'https://campus.example.org'
const repo = 'https://git.example.org/lab/dsh'
const trialSite = 'https://trial.henubci.test:35443'
const trialRepo = 'https://git.henubci.test/lab/dsh'
const first = '0.14.0-dev.1'
const second = '0.14.0-dev.2'
const command = fileURLToPath(new URL('./market.mjs', import.meta.url))
const cli = (...args) => spawnSync(process.execPath, [command, ...args], { encoding: 'utf8' })
const json = async path => JSON.parse(await readFile(path, 'utf8'))

async function sandbox(t) {
  const root = await mkdtemp(join(tmpdir(), 'henubci-market-'))
  t.after(() => rm(root, { recursive: true, force: true }))
  return root
}

async function fixture(t, trial = true) {
  const root = await sandbox(t)
  const dir = join(root, 'repo')
  const index = join(root, 'index.json')
  const url = trial ? trialRepo : repo
  const git = (...args) => execFileSync('git', ['-C', dir, ...args], {
    env: { PATH: process.env.PATH, HOME: root, TMPDIR: root, GIT_CONFIG_NOSYSTEM: '1' },
    encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'],
  }).trim()
  const commit = () => {
    git('add', '-A')
    git('-c', 'user.name=Fixture', '-c', 'user.email=test@example.org', 'commit', '-qm', 'fixture')
    return git('rev-parse', 'HEAD')
  }
  const result = cli('pack', trial ? trialSite : site, dir, first, ...(trial ? ['--trial'] : []))
  assert.equal(result.status, 0, result.stderr)
  git('init', '-q')
  return { root, dir, url, index, git, commit, one: commit() }
}

test('only trusted HTTPS origins, two known versions and read-only flags are accepted', async t => {
  const root = await sandbox(t)
  const dir = join(root, 'out')
  for (const origin of ['https://localhost', 'https://intranet', 'https://box.lan',
    'https://box.internal', 'https://box.localhost', 'https://box.a', 'https://10.1.2.3', 'https://[::1]',
    'https://127.0.0.1', 'https://0x7f000001', 'https://user:token@campus.example.org',
    site + '/connect/mcp', site + '?token=x', site + '#value', 'http://campus.example.org']) {
    await assert.rejects(pack(origin, dir, first, true))
  }
  await assert.rejects(pack(trialSite, dir, second))
  await assert.rejects(pack(site, dir, '0.14.0'))
  for (const flags of [['--trial', '--trial'], ['--chat'], ['--trial', '--chat']]) {
    assert.equal(cli('pack', site, dir, second, ...flags).status, 1)
  }
  assert.deepEqual(await readdir(root), [])
})

for (const trial of [false, true]) {
  test('release is read-only, self-contained and uses the ZIP identity, trial=' + trial, async t => {
    const dir = join(await sandbox(t), 'pkg')
    const origin = trial ? trialSite : site
    await pack(origin, dir, second, trial)
    const read = path => readFile(join(dir, path), 'utf8')
    const manifest = JSON.parse(await read('package.json'))
    assert.equal(manifest.name, 'henubci-dsh-remote' + (trial ? '-trial-b' : ''))
    assert.equal(manifest.version, second)
    assert.equal(manifest.homepage, origin)
    assert.deepEqual(manifest.engines, { dsh: '0.2.2-rc.5' })
    for (const field of ['scripts', 'private', 'dependencies']) assert.equal(manifest[field], undefined)
    const [{ insert }] = JSON.parse(await read(manifest.dsh.bundle.patch))
    const { key, mcp } = remoteConfig(origin, false, trial)
    const runtime = await import(pathToFileURL(join(dir, manifest.main)))
    assert.deepEqual(insert, [mcp, { id: runtime.name, name: manifest.name }])
    assert.equal(mcp.config.headers['x-henubci-access'], 'read')
    assert.equal(mcp.config.headers.Authorization, 'Bearer ${credential:' + key + '}')
    let loaded
    runtime.apply({ skills: { register: skill => { loaded = skill } } })
    assert.equal(loaded.name, trial ? 'henubci-trial-b-remote' : 'henubci-remote')
    assert.match(loaded.content, /只用于查询/)
    assert.ok((await read('README.md')).includes(key))
    assert.match(await read('README.md'), /8 小时.*重启.*替换/)
    assert.match(await read('CHANGELOG.md'), /dev\.2[\s\S]+dev\.1/)
    const files = (await readdir(dir, { recursive: true, withFileTypes: true })).filter(f => f.isFile())
    assert.equal(files.length, 6)
    for (const f of files) {
      const text = await readFile(join(f.parentPath, f.name), 'utf8')
      assert.doesNotMatch(text, /chatExecution|decide_operation|_CHAT|Bearer (?!\$\{credential:)|localhost|127\.0\.0\.1|\/Users\/|\.sock/)
    }
    await assert.rejects(pack(origin, dir, first, trial), { code: 'EEXIST' })
  })
}

test('multi-version CLI verifies commit contents, ignores dirty working tree and never overwrites', async t => {
  const { root, dir, index, url, git, commit, one } = await fixture(t)
  const next = join(root, 'next')
  await pack(trialSite, next, second, true)
  await cp(next, dir, { recursive: true })
  const two = commit()
  await writeFile(join(dir, 'package.json'), 'not committed')
  const result = cli('index', dir, url, index, one, two, '--trial')
  assert.equal(result.status, 0, result.stderr)
  const data = await json(index)
  assert.equal(data.format, 1)
  assert.equal(data.plugins.length, 1)
  const [plugin] = data.plugins
  assert.equal(plugin.name, 'henubci-dsh-remote-trial-b')
  assert.equal(plugin.homepage, trialSite)
  assert.deepEqual(plugin.repository, { url })
  assert.deepEqual(plugin.versions, [two, one].map((sha, i) => ({
    version: i ? first : second,
    publishTimestamp: Number(git('show', '-s', '--format=%ct', sha)),
    engines: { dsh: '0.2.2-rc.5' },
    source: { type: 'git', url, commit: sha },
  })))
  await assert.rejects(buildIndex(dir, url, index, [one], true), { code: 'EEXIST' })
  assert.deepEqual(await json(index), data)
})

test('invalid sources, duplicate versions, wrong environment, non-commits and foreign sites fail closed', async t => {
  const { root, dir, index, url, git, commit, one } = await fixture(t, false)
  for (const bad of [url + '.git', url + '.tgz', url + '/', url + '#ref', url + '?key=x',
    url + '/..', 'https://git.example.org/repo', 'http://git.example.org/lab/dsh',
    'https://u:t@git.example.org/lab/dsh', 'https://host.local/lab/dsh', url + 'a'.repeat(500), trialRepo]) {
    await assert.rejects(buildIndex(dir, bad, index, [one]))
  }
  for (const commits of [[], ['HEAD'], [one.slice(0, 12)], ['a'.repeat(40)], [one, one],
    [git('rev-parse', 'HEAD^{tree}')]]) {
    await assert.rejects(buildIndex(dir, url, index, commits))
  }
  await assert.rejects(buildIndex(dir, url, index, [one], true), /不一致/)
  const other = join(root, 'other')
  await pack('https://other.example.org', other, second)
  await cp(other, dir, { recursive: true })
  await assert.rejects(buildIndex(dir, url, index, [one, commit()]), /混用/)
  await assert.rejects(readFile(index), { code: 'ENOENT' })
  const data = await buildIndex(dir, url, index, [one])
  assert.equal(data.plugins[0].name, 'henubci-dsh-remote')
})

test('index rejects tampered contents, executable bits, lifecycle scripts and unlisted files', async t => {
  const { dir, index, url, commit } = await fixture(t)
  const invalid = async () => {
    await assert.rejects(buildIndex(dir, url, index, [commit()], true), /不一致|多余/)
    await assert.rejects(readFile(index), { code: 'ENOENT' })
  }
  const runtime = join(dir, 'skill.mjs')
  await chmod(runtime, 0o755)
  await invalid()
  await chmod(runtime, 0o644)
  const patch = join(dir, 'cordis.patch.yml')
  const original = await readFile(patch, 'utf8')
  await writeFile(patch, original.replace('"read"', '"chat"'))
  await invalid()
  await writeFile(patch, original)
  const path = join(dir, 'package.json')
  const manifest = await json(path)
  await writeFile(path, JSON.stringify({ ...manifest, scripts: { prepare: 'exit 1' } }))
  await invalid()
  await writeFile(join(dir, '.env'), 'TOKEN=dummy')
  await invalid()
})

test('installed DSH validator accepts the generated index and pins the exact root commit', {
  skip: !process.env.HENUBCI_TEST_DSH_CLI,
}, async t => {
  const { dir, index, url, one } = await fixture(t)
  const require = createRequire(await realpath(process.env.HENUBCI_TEST_DSH_CLI))
  const module = require.resolve('@deepseek-ai/dsh-plugin-market-index')
  const { parseMarketIndex, marketInstallTarget } = await import(pathToFileURL(module))
  await buildIndex(dir, url, index, [one], true)
  const data = parseMarketIndex(await json(index), trialSite + '/dsh/index.json')
  const [plugin] = data.plugins
  assert.deepEqual(marketInstallTarget(plugin.name, plugin.versions[0]), { spec: 'git+' + url + '.git#' + one })
})
