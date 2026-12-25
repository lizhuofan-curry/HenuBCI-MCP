import { test } from 'node:test'
import assert from 'node:assert/strict'
import { question } from './index.mjs'

const key = '10000000-2000-4000-8000-000000000001'
const current = { tool: 'request_task_confirmation', key, agent: {} }
const labels = ['暂不处理，保留草稿','确认布置任务 · 000001 · abc12345','拒绝此草稿 · 000001 · abc12345']
const params = {
  mode: 'form', message: '布置任务\n编号 ' + key + ' · 本机模拟',
  requestedSchema: { type: 'object', required:['decision'], properties:{decision:{type:'string', enum:labels}} }
}
const ask = (answer, data=params, signal=new AbortController().signal) =>
  question({ask: async req => {
    assert.equal(req.agent, current.agent)
    const {id,options,question:text} = req.questions[0]
    assert.equal(text, data.message)
    assert.deepEqual(options.map(o=>o.label),labels)
    return {answers:answer(id)}
  }},current,data,signal)

test('explicit click, no free-text approval',async()=>{
  for(const selected of [labels[1],labels[2]])
    assert.deepEqual(await ask(id=>[{id,selected:[selected]}]), {action:'accept',content:{decision:selected}})
})
test('default, close, duplicate, extra text and stale IDs stay pending',async()=>{
  for(const answer of [()=>[], id=>[{id,selected:[labels[0]]}], id=>[{id,selected:labels.slice(1)}],
    id=>[{id,selected:[],custom:labels[1]}],id=>[{id,selected:[labels[1]],custom:'y'}],
    ()=>[{id:'stale',selected:[labels[1]]}], id=>[{id,selected:[labels[1]]},{id,selected:[labels[2]]}]])
    assert.deepEqual(await ask(answer), {action:'cancel'})
})
test('different draft and URL mode never show a card',async()=>{
  for(const data of [{...params,message:'wrong draft'},{...params,mode:'url'}])
    assert.deepEqual(await ask(()=>assert.fail(),data),{action:'cancel'})
})
test('late answer after cancellation cannot authorize',async()=>{
  const ctrl=new AbortController()
  const result=await ask(id=>{ ctrl.abort(); return [{id,selected:[labels[1]]}] },params,ctrl.signal)
  assert.deepEqual(result,{action:'cancel'})
})

test('channel management is local to the current DSH agent and hidden in demo', async () => {
  const {apply} = await import('./index.mjs')
  const tools = new Map()
  const agent = {id:1,session:{header:{origin:'user'}}}
  const ctx = {agents:new Map([[1,agent]]),tools:{register:t=>tools.set(t.name,t)},effect(){},on(){}}
  apply(ctx, {root:'/example', demo:true})
  assert.deepEqual([...tools.keys()], ['henubci_inline_demo_inline_card'])
  tools.clear()
  apply(ctx, {root:'/example'})
  const status = tools.get('henubci_inline_get_confirmation_status')
  const leave = tools.get('henubci_inline_disconnect_confirmation_client')
  const exec = {agent, signal:new AbortController().signal}
  assert.deepEqual(await status.execute({},exec),{paired:false})
  assert.equal((await leave.execute({},exec)).reason,'not_paired')
  assert.ok((await status.execute({}, {...exec,agent:{...agent}})).notice)
  assert.ok((await leave.execute({approve:true},exec)).notice)
})

test('remote card channel is explicit and incompatible with sandbox', async () => {
  const {apply}=await import('./index.mjs')
  for (const channel of ['', '../x', 'qa\\x',1, {}, 'a'.repeat(25)]) {
    assert.throws(()=>apply({}, {root:'/example',channel}), /通道名/)
  }
  assert.throws(()=>apply({}, {root:'/example',channel:'dsh',demo:true}),/通道名/)
})

test('demo requires matching decision, original ID, reason and counts', async()=>{
  const {matchesDemoReceipt}=await import('./index.mjs')
  for(const [state,reason,field] of [['declined',null,'declined'],['done',null,'created'],
      ['pending','form_timeout','pending'],['pending','form_cancelled','pending']]){
    const row={operationId:key,state,reason}
    const counts={created:0,declined:0,pending:0,[field]:1}
    const data={...counts,...row}
    const read={...counts,receipts:[row]}
    assert.ok(matchesDemoReceipt(data,read))
    for(const bad of [{[field]:0},{receipts:[]},{receipts:[row,row]},
        {receipts:[{...row,state:'other'}]},{receipts:[{...row,reason:'other'}]},
        {receipts:[{...row,operationId:'other'}]}]){
      assert.equal(matchesDemoReceipt(data,{...read,...bad}),false)
    }
  }
})

test('negative-only sandbox exposes no creation label', async()=>{
  const {apply}=await import('./index.mjs')
  const tools = new Map()
  const agent={id:2,session:{header:{origin:'user'}}}
  const ctx={agents:new Map([[2,agent]]),tools:{register:t=>tools.set(t.name,t)},effect(){},on(){}}
  apply(ctx,{root:'/example',demo:true,negativeOnly:true})
  assert.deepEqual([...tools.keys()],['henubci_inline_demo_inline_card'])
})
