// Runtime skill provider for a DSH bundle. All network and credential
// handling stays in the host's own MCP client.
import { readFileSync } from 'node:fs'

const raw = readFileSync(new URL('./henubci-remote/SKILL.md', import.meta.url), 'utf8')
const match = /^---\nname: (henubci(?:-trial-(?:b|rc2))?-remote)\ndescription: ([^\n]+)\n---\n([\s\S]+)$/u.exec(raw.replaceAll('\r\n', '\n'))
if (!match) throw new Error('HenuBCI Skill 文件不完整，请重新导入。')

export const name = match[1] + '-skill'
export const inject = ['skills']

export function apply(ctx) {
  ctx.skills.register({ name: match[1], description: match[2], source: 'bundled', content: match[3].trim() })
}
