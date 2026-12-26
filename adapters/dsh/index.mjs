// DSH adapter for the local, independently paired approval channel only.
// Never register a tool that accepts a UI response, ticket, or credential.
import { randomUUID } from 'node:crypto'
import { existsSync } from 'node:fs'
import { isAbsolute, join } from 'node:path'
import { Client } from '@modelcontextprotocol/client'
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio'

export const name = 'henubci-dsh-inline'
export const inject = ['tools', 'userQuestions', 'agents']
const pair = 'pair_confirmation_client'
const status = 'get_confirmation_status'
const leave = 'disconnect_confirmation_client'
const decide = 'request_task_confirmation'
const demo = 'demo_inline_card'
const uuid = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/
const cancel = () => ({ action: 'cancel' })
const pairingOptions = ['暂不配对', '已在独立终端核对，仅信任本次连接']

export async function question(service, current, params, signal) {
  const { message, requestedSchema: schema, mode } = params
  if (mode !== 'form' || typeof message !== 'string' || message.length > 10240 ||
      schema?.type !== 'object' || Object.keys(schema.properties ?? {}).length !== 1 ||
      schema.required?.length !== 1 || signal.aborted) return cancel()
  const pairing = current.tool === pair
  const field = pairing ? 'trusted' : 'decision'
  const prop = schema.properties[field]
  if (!prop || schema.required[0] !== field) return cancel()
  const labels = pairing
    ? (message.includes('双窗口核对   ') ? ['暂不配对', '已核对独立窗口，仅信任本次连接'] : pairingOptions)
    : prop.enum
  if (pairing) {
    if (prop.type !== 'boolean' || !message.startsWith('仅配对当前客户端 · 布置、分工、提交、验收使用对话内单选')) return cancel()
  } else {
    const key = current.tool === demo && message.startsWith('【本机模拟】布置任务')
      ? message.split('\n')[1]?.split(' ')[1] : current.key
    const negative = current.tool === demo && current.negativeOnly === true
    if (![decide,demo].includes(current.tool) || !uuid.test(key) ||
        !message.split('\n')[1]?.startsWith('编号 ' + key + ' · ') ||
        prop.type !== 'string' || !Array.isArray(labels) || labels.length !== (negative ? 2 : 3) ||
        labels[0] !== '暂不处理，保留草稿' ||
        !/^拒绝此草稿 · [a-f0-9]{6} · [a-f0-9]{8}$/.test(labels.at(-1)) ||
        labels.at(-1).split(' · ')[1] !== key.slice(-6)) return cancel()
    if (!negative && (!/^确认(布置任务|替换名单|提交成果|验收或退回) · [a-f0-9]{6} · [a-f0-9]{8}$/.test(labels[1]) ||
        labels[2] !== '拒绝此草稿 · ' + labels[1].split(' · ').slice(1).join(' · '))) return cancel()
  }
  const id = randomUUID()
  // question is a plain text slot. Do not feed untrusted draft data to Markdown.
  const item = { id, header: 'HenuBCI · 请展开并核对完整内容', question: message,
    options: labels.map(label => ({ label })), multiSelect: false }
  const reply = await service.ask({ agent: current.agent, signal, questions: [item] })
  const answer = reply?.answers?.[0]
  if (signal.aborted || reply?.answers?.length !== 1 || answer?.id !== id ||
      answer.custom !== undefined || !Array.isArray(answer.selected) || answer.selected.length !== 1 ||
      !labels.includes(answer.selected[0]) || answer.selected[0] === labels[0]) return cancel()
  return { action: 'accept', content: { [field]: pairing ? true : answer.selected[0] } }
}

export function matchesDemoReceipt(data, read) {
  if (!uuid.test(data?.operationId) || !Array.isArray(read?.receipts)) return false
  const rows = read.receipts.filter(row => row?.operationId === data.operationId)
  const field = {done:'created',declined:'declined',pending:'pending'}[data.state]
  return Boolean(field && data[field] > 0 && rows.length === 1 &&
    rows[0].state === data.state && rows[0].reason === data.reason &&
    (data.state === 'pending' ? ['form_cancelled','form_timeout','form_interrupted','invalid_form'].includes(data.reason)
                              : data.reason === null) &&
    ['created','declined','pending'].every(k => Number.isSafeInteger(data[k]) && data[k] >= 0 && read[k] === data[k]))
}

export function apply(ctx, config) {
  const root = config.root
  if (config.demo !== undefined && typeof config.demo !== 'boolean') throw Error('demo 仅接受布尔值')
  const sandbox = config.demo === true
  if (config.negativeOnly !== undefined && (!sandbox || typeof config.negativeOnly !== 'boolean'))
    throw Error('negativeOnly 仅限模拟连接')
  const negativeOnly = config.negativeOnly === true
  const cardName = config.channel
  if (cardName !== undefined && (sandbox || typeof cardName !== 'string' || !/^[a-z][a-z0-9_-]{0,23}$/.test(cardName)))
    throw Error('仅支持独立的远程草稿通道名')
  if (!isAbsolute(root)) throw Error('HenuBCI 需要可信安装目录的绝对路径')
  // Only one live client may consume a pairing. Never share it with another agent.
  let owner, active, client, timer
  const close = () => {
    clearTimeout(timer)
    active?.stop.abort()
    const last = client
    client = owner = undefined
    return last?.close().catch(() => {})
  }
  ctx.effect(() => close)
  ctx.on('agent/disposed', ({agent}) => { if (owner === agent) return close() })
  const fail = () => ({ notice: '没有取得有效回执。先查询原操作，不要重新创建。' })
  async function run(tool, args, exec) {
    const agent = exec.agent
    if (!agent || ctx.agents.get(agent.id) !== agent || agent.session.header.origin === 'subagent' ||
        exec.signal.aborted || active || (owner && agent !== owner)) return fail()
    const key = args.operation_id
    if (tool === decide && (typeof key !== 'string' || !uuid.test(key))) return fail()
    if (Object.keys(args).length !== (tool === decide ? 1 : 0) || (tool === decide && !Object.hasOwn(args, 'operation_id'))) return fail()
    if (!client && tool === status) return { paired:false }
    if (!client && tool === leave) return { disconnected:false, reason:'not_paired' }
    if (tool === decide && !client) return { reason: 'not_paired', operationId: key }
    if (tool === pair && client) return { notice: '已有配对，请先断开旧配对。' }
    const stop = new AbortController()
    const signal = AbortSignal.any([exec.signal, stop.signal, AbortSignal.timeout(130000)])
    const current = active = { tool, agent, key, stop, signal, negativeOnly, asked: false }
    try {
      if (!client && (tool === pair || sandbox)) {
        owner = agent
        const channel = client = new Client({ name, version: '1' }, { capabilities: { elicitation: {form: {}} } })
        channel.setRequestHandler('elicitation/create', async (request, extra) => {
          const pending = active
          if (client !== channel || !pending || pending.asked || owner !== pending.agent) return cancel()
          pending.asked = true
          try {
            const answer = await question(ctx.userQuestions, pending, request.params,
              AbortSignal.any([pending.signal, extra.mcpReq.signal, AbortSignal.timeout(sandbox ? 120000 : 110000)]))
            return active === pending && client === channel ? answer : cancel()
          } catch { return cancel() }
        })
        const demoFile = join(root, 'examples', 'inline_demo.py')
        await channel.connect(new StdioClientTransport({
          command: join(root, '.venv/bin/python'), cwd: root, stderr: 'ignore',
          args: cardName ? ['-B','-m','henubci_mcp.portable','--cards',cardName] : sandbox ? ['-B',existsSync(demoFile) ? demoFile : join(root, 'inline_demo.py'),...(negativeOnly?['--negative-only']:[])] : ['-B', join(root, 'server.py'), '--tasks', '--profile', 'receipts'], env: {PATH: '/usr/bin:/bin', LANG: 'en_US.UTF-8'}
        }))
        if (client !== channel || signal.aborted) throw Error()
      }
      const reply = await client.callTool({name: tool, arguments: args}, {signal, timeout: 125000})
      if (sandbox) {
        if (reply.isError || !reply.structuredContent || signal.aborted) throw Error()
        const data = reply.structuredContent
        const read = await client.callTool({name:'demo_inline_result',arguments:{}},{signal,timeout:5000})
        if (read.isError || signal.aborted || !current.asked ||
            !matchesDemoReceipt(data, read.structuredContent) || (negativeOnly && data.created !== 0)) return fail()
        const {created,declined,pending,state,reason,operationId} = data
        return {source:'仅本机模拟',created,declined,pending,state,reason,operationId,verified:true}
      }
      const result = reply.structuredContent?.result
      if (reply.isError || !result || signal.aborted) throw Error()
      if (tool === status || tool === leave) {
        if (current.asked) throw Error()
        if (tool === leave) {
          if (result.disconnected || result.reason === 'not_paired') await close()
          return {disconnected:result.disconnected === true, reason:result.reason}
        }
        if (!result.paired) await close()
        return {paired:result.paired === true, validSeconds:result.validSeconds}
      }
      if (tool === pair) {
        if (!current.asked || !result.paired || !result.inlineActions?.length) {
          await close()
          return { paired: false, reason: result.reason ?? 'pair_incomplete' }
        }
        timer = setTimeout(close, 900000)
        timer.unref()
        return { paired: true, inlineActions: result.inlineActions }
      }
      if (result.receipt?.operationId === key && current.asked && ['done','declined'].includes(result.receipt.state))
        return {operationId: key, state: result.receipt.state}
      if (result.paired === false) await close()
      return { operationId: key, reason: result.reason ?? 'no_receipt', notice: '请查询原操作回执。' }
    } catch {
      await close()
      return fail()
    } finally {
      stop.abort()
      active = undefined
    }
  }
  for (const tool of sandbox ? [demo] : [pair, decide, status, leave]) {
    const properties = tool !== decide ? {} : {operation_id: {type:'string', pattern: uuid.source}}
    ctx.tools.register({
      name: 'henubci_inline_' + tool,
      description: sandbox ? '明确要求后显示本机模拟任务确认卡，无真实账号和业务。' :
        tool === status ? '仅查看当前 DSH 会话的配对状态和剩余秒数。' :
        tool === leave ? '仅本人明确要求时断开本对话配对，不改草稿。' :
        tool === pair ? (cardName ? '本人要求后连接控制中心独立配对窗口。禁止索要配对码。' : '本人要求后连接 pair --inline。禁止索要配对码。') :
        '仅在本人要求后向 DSH 对话框发送原草稿。由本人选择，随后查原回执。不可自动回答。',
      parameters: {type:'object', properties, required:Object.keys(properties), additionalProperties:false},
      output: {schema:{type:'object',additionalProperties:true},
        render: (_, value) => [{type:'text', text:JSON.stringify(value)}]},
      execute: (args, exec) => run(tool, args, exec)
    })
  }
}
