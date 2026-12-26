"""Antigravity inline MCP App experiment. Only in-memory fixtures, no business bridge."""
import secrets
import time
from uuid import uuid4

from mcp.server.fastmcp import Context, FastMCP
from mcp.types import CallToolResult, TextContent, ToolAnnotations

URI = "ui://henubci/inline-demo.html"
MIME = "text/html;profile=mcp-app"
HTML = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<style>
:root{color-scheme:light dark;font:14px system-ui}body{margin:6px}
section{padding:12px;border:1px solid #8896a877;border-radius:12px;margin:8px 0}
button{margin:8px 8px 0 0;padding:8px 12px;border:1px solid #8896a8;border-radius:8px;
background:none;color:inherit;cursor:pointer}button:disabled{opacity:.5}button[aria-pressed=true]{background:#175d78;color:white}button{padding:8px;margin-right:5px}button.submit{display:block;font-weight:600}
strong{color:#219b88}p{margin:6px 0}output{display:block;margin-top:6px}
</style><strong>HenuBCI · 本机模拟核对</strong>
<p>模拟周报 · 仅本人 · 不发送通知。先选动作，再核对下方提交按钮。未提交不会改变草稿。</p>
<div id="cards">正在连接模拟服务…</div>
<script>
const cards=document.getElementById('cards');
let seq=0, mounted=false;
const send=msg=>parent.postMessage({jsonrpc:'2.0',...msg},'*');
const requests=new Map();
function rpc(method,params){
  return new Promise((resolve,reject)=>{
    const id=++seq;
    const timeout=setTimeout(()=>{requests.delete(id);reject()},30000);
    requests.set(id,m=>{clearTimeout(timeout);m.error?reject():resolve(m.result)});
    send({id,method,params});
  });
}
const resize=()=>send({method:'ui/notifications/size-changed',params:{height:document.body.scrollHeight+14}});
function mount(data){
  if(mounted)return;
  mounted=true;
  const rows=data._meta?.demoRows;
  if(!Array.isArray(rows)){cards.textContent='未收到独立卡片数据，未执行。请查模拟回执。';return}
  cards.replaceChildren();
  for(const row of rows){
    const section=document.createElement('section'), status=document.createElement('output');
    section.append(row.label,document.createElement('br'));
    let locked=false, selected=null;
    const submit=document.createElement('button');
    submit.className='submit';
    submit.textContent='请先选择';
    submit.disabled=true;
    const lock=()=>{locked=true;section.querySelectorAll('button').forEach(b=>b.disabled=true)};
    for(const [label,ticket] of row.options){
      const button=document.createElement('button');
      button.textContent=label;
      button.setAttribute('aria-pressed','false');
      button.onclick=event=>{
        if(!event.isTrusted||locked)return;
        for(const b of section.querySelectorAll('[aria-pressed]'))b.setAttribute('aria-pressed',String(b===button));
        selected={button,label,ticket};
        submit.textContent='提交 '+row.label[0]+' · '+label;
        submit.disabled=false;
        resize();
      };
      section.append(button);
    }
    submit.onclick=async event=>{
      if(!event.isTrusted||locked||!selected)return;
      const {button,label,ticket}=selected;
      if(button.getAttribute('aria-pressed')!=='true'||button.textContent!==label)return;
      lock();status.textContent='正在核对…';
      try{
        const reply=await rpc('tools/call',{name:'demo_app_response',
          arguments:{ticket,operation_id:row.key,action:label}});
        status.textContent=reply.content[0].text;
      }catch{status.textContent='未收到回执，请查原模拟记录。'}
      resize();
    };
    section.append(submit,status);cards.append(section);
    function tick(){
      if(locked)return;
      const left=Math.ceil((row.until-Date.now())/1000);
      if(left>0){status.textContent='剩余 '+left+' 秒';setTimeout(tick,500)}
      else{lock();status.textContent='已到期，保留草稿。以服务回查为准。'}
    }
    tick();
  }
  resize();
}
addEventListener('message',e=>{
  const m=e.data;
  if(e.source!==parent||m?.jsonrpc!=='2.0')return;
  if(m.method==='ui/notifications/tool-result')mount(m.params);
  else if(!m.method&&requests.has(m.id)){requests.get(m.id)(m);requests.delete(m.id)}
});
rpc('ui/initialize',{appInfo:{name:'HenuBCI demo',version:'0.14.0-rc.2'},appCapabilities:{},protocolVersion:'2026-01-26'})
.then(()=>{send({method:'ui/notifications/initialized',params:{}});resize()})
.catch(()=>cards.textContent='无法连接卡片，未执行。');
</script></html>"""


class Demo:
    def __init__(self, negative_only=False):
        self.negative_only = negative_only
        self.records = {}
        self.tickets = {}

    def start(self):
        if self.records:
            return []
        rows = []
        for label, seconds in [('A · 拒绝流程', 180), ('B · 取消流程', 180),
                               ('C · 超时流程（请勿点击）', 45), ('D · 确认流程', 180)]:
            if self.negative_only and label.startswith('D'):
                continue
            key = str(uuid4())
            self.records[key] = dict(operationId=key, case=label[0], state='pending',
                                     reason='waiting', deadline=time.monotonic()+seconds)
            options = []
            for text, state, reason in [('取消保留','pending','form_cancelled'),
                                        ('拒绝','declined',None), ('确认创建','done',None)]:
                if self.negative_only and state == "done":
                    continue
                ticket = secrets.token_urlsafe(32)
                self.tickets[ticket] = (key, state, reason, text)
                options.append([text, ticket])
            rows.append(dict(label=label, key=key, until=int((time.time()+seconds)*1000), options=options))
        return rows

    def result(self):
        for row in self.records.values():
            if row['reason'] == 'waiting' and time.monotonic() >= row['deadline']:
                row['reason'] = 'form_timeout'
        self.tickets = {k:v for k,v in self.tickets.items() if self.records[v[0]]['reason']=='waiting'}
        rows = [{k:v for k,v in row.items() if k!='deadline'} for row in self.records.values()]
        states = [r['state'] for r in rows]
        return dict(source='仅本机模拟', receipts=rows, created=states.count('done'),
                    declined=states.count('declined'), pending=states.count('pending'))

    def respond(self, ticket, operation_id, action):
        self.result()
        item = self.tickets.get(ticket)
        if not item:
            return '选项无效、过期或已处理，请查原回执。'
        key, state, reason, label = item
        if key != operation_id or label != action:
            return '按钮与原操作不匹配，未执行。'
        row = self.records[key]
        if time.monotonic() >= row['deadline']:
            self.result()
            return '已过期，保留草稿。'
        row.update(state=state, reason=reason, selected=label)
        self.result()
        return f"{row['case']} · {state} · {reason or '已核对'}"


def make_app(event=lambda *args: None, *, negative_only=False):
    app = FastMCP('HenuBCI 本机模拟卡片', log_level='ERROR')
    demo = Demo(negative_only)
    def hints(read):
        return ToolAnnotations(readOnlyHint=read, destructiveHint=False, idempotentHint=read, openWorldHint=False)

    @app.resource(URI, mime_type=MIME, meta={'ui':{'csp':{'connectDomains':[], 'resourceDomains':[]}}})
    def view() -> str:
        event('view')
        return HTML.replace('本机模拟核对','禁止创建 · 负向复测') if negative_only else HTML

    @app.tool(meta={'ui':{'resourceUri':URI}}, annotations=hints(False))
    async def demo_app_card(ctx: Context) -> CallToolResult:
        """仅应本人要求显示一次本机模拟卡，绝不代答。无需业务连接。"""
        caps = ctx.session.client_params.capabilities
        extensions = getattr(caps, 'extensions', None) or {}
        supported = isinstance(extensions.get('io.modelcontextprotocol/ui'), dict)
        event('app_capability', supported)
        rows = demo.start() if supported else []
        text = ('本机模拟草稿已准备，请本人在卡片选择。未收到选择不算执行。' if rows
                else '没有新增卡片，请查询原模拟回执。' if supported
                else '当前会话未声明 MCP Apps 支持，未执行。')
        return CallToolResult(content=[TextContent(type='text', text=text)], _meta={'demoRows':rows})

    @app.tool(meta={'ui':{'visibility':['app']}}, annotations=hints(False))
    async def demo_app_response(ticket: str, operation_id: str, action: str) -> CallToolResult:
        """仅模拟卡片按钮可用。禁止模型调用。"""
        text = demo.respond(ticket, operation_id, action)
        event('response', text, action if action in ('取消保留','拒绝','确认创建') else 'invalid')
        return CallToolResult(content=[TextContent(type='text',text=text)])

    @app.tool(annotations=hints(True))
    async def demo_app_result() -> dict:
        """只读回查本机模拟卡各份回执。"""
        result = demo.result()
        event('read',[(r['case'],r['state'],r['reason']) for r in result['receipts']])
        return result

    return app


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--negative-only',action='store_true')
    make_app(negative_only=parser.parse_args().negative_only).run(transport='stdio')
