"""No-script OAuth pages. Only operator-validated callback URLs enter the CSP."""
import base64
import hashlib
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from heapq import nlargest
from html import escape

from starlette.responses import HTMLResponse

from .app import HEADERS

ZONE = timezone(timedelta(hours=8))
RECENT_LIMIT = 12
# Fixed labels only. Never turn user input or server output into activity text.
ACTIVITY = {
    "get_today_courses": "今日课表", "get_my_task_summary": "任务摘要",
    "get_my_dashboard": "个人概览", "search_members": "查找成员",
    "get_my_schedule": "我的课表", "find_common_free_time": "共同空闲",
    "list_tasks": "任务列表", "get_task_detail": "任务详情",
    "list_task_attachments": "任务附件", "get_week_schedule": "每周课表",
    "get_task_calendar": "任务日历", "find_meeting_slots": "可用会议时间",
    "plan_task_slots": "任务排期", "get_work_record_detail": "工作记录详情",
    "get_work_history": "工作历史", "get_weekly_activity": "本周活动",
    "list_work_records": "工作记录", "list_notifications": "消息列表",
    "search_tasks": "搜索任务", "get_task_full_context": "任务完整资料",
    "compare_task_versions": "对比任务版本", "get_daily_briefing": "今日简报",
    "get_deadline_overview": "临期任务", "get_task_notifications": "任务消息",
    "get_task_progress": "任务进度", "get_task_timeline": "任务时间线",
    "generate_activity_report": "活动报告", "list_project_groups": "项目小组",
    "list_unbound_attachments": "未关联附件", "get_my_permissions": "核对权限",
    "get_delivery_plan": "交付计划", "get_task_actions": "可选任务操作",
    "prepare_create_task": "起草任务或公告", "decide_operation_in_chat": "提交对话决定",
    "wait_operation_result": "等待执行结果", "get_operation_status": "查询执行结果",
    "get_operation_preview": "查看草稿", "find_executor": "查找执行人",
    "prepare_task": "起草任务", "get_task_receipt": "查询任务回执",
}

CSS = """
:root{color-scheme:light;--paper:#f6f4ed;--soft:#fcfbf7;--ink:#202021;--text:#615e55;--line:#dbd8cd;
--gold:#76500e;--tint:#ffebac;--danger:#963827}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.6 system-ui,"PingFang SC",sans-serif}
header{background:var(--soft);border-bottom:1px solid var(--line);padding:17px max(5%,env(safe-area-inset-left));
display:flex;align-items:center;gap:18px;font-size:14px;color:var(--text)}
header b{display:flex;align-items:center;gap:9px;font-size:18px;color:var(--ink)}
header svg{width:32px;height:32px;border-radius:9px;background:#ffe49b}
header span{border-left:1px solid var(--line);padding-left:18px}
main{max-width:848px;margin:clamp(28px,6vw,70px) auto 80px;padding:0 24px;overflow-wrap:anywhere}
h1{font-size:clamp(26px,4vw,36px);line-height:1.28;letter-spacing:-.03em;margin:6px 0 12px}
h2{font-size:19px;margin:32px 0 6px}
h3{font-size:16px;margin:0}
small,.label{font-size:14px;color:var(--text)}
.eyebrow{color:var(--gold);font-size:13px;font-weight:650;letter-spacing:.07em}
p{color:var(--text);margin:6px 0 14px}strong{color:var(--ink)}
label{font-weight:550;display:block;font-size:14px}
.fields{display:flex;gap:16px;flex-wrap:wrap;margin:20px 0 12px}
.fields label{flex:auto;min-width:0}
input,select,button,a{font:inherit;color:inherit;max-width:100%;background:var(--soft);border:1px solid #cfcbbd;
border-radius:9px;padding:10px 15px;min-height:44px}
input:not([type=checkbox]),select{display:block;width:100%;margin-top:6px;font-size:16px;font-weight:400}
input[type=checkbox]{min-height:0;width:18px;height:18px;accent-color:var(--gold);vertical-align:-3px;margin:0 8px 0 0}
button,a{display:inline-block;margin:10px 0;font-size:15px;cursor:pointer;font-weight:550;text-decoration:none;text-align:center}
a,button[value=read],button[value=allow],button[name=create_pat]{background:var(--tint);color:#372a11;border-color:#eed385}
button:hover,a:hover{border-color:var(--gold);background:#fff3c9}
button[value=deny]{margin:14px 0;background:transparent}
button[name^=revoke],button[value=revoke]{color:var(--danger);background:transparent}
:focus-visible{outline:3px solid var(--gold);outline-offset:3px}
code{display:block;font:15px/1.6 ui-monospace,monospace;border:1px solid var(--line);padding:13px;
background:var(--soft);border-radius:9px;user-select:all}
.choice,.device,.bulk{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:16px;align-items:center;
border-top:1px solid var(--line);padding:16px 0}
.choice button,.device button,.bulk button{margin:0}
.choice p,.device p,.bulk p{margin:3px 0 0;font-size:14px}
.choices{margin-top:22px;border-bottom:1px solid var(--line)}
.device h3{color:var(--gold)}
.device small{display:block}
.bulk{margin:14px 0 0}
.bulk h2{margin:0}
.recent{padding:0;list-style:none;font-size:14px;font-variant-numeric:tabular-nums}
.recent li{display:grid;grid-template-columns:124px minmax(0,1fr) auto;gap:12px;align-items:center;padding:10px 0;
border-top:1px solid var(--line)}
.recent time{color:var(--text)}
.recent span{font-weight:550}
.recent b{color:var(--gold);font-weight:550}
.handoff{margin:18px 0 24px;padding-left:14px;border-left:3px solid #d5a735;font-size:15px}
.handoff bdi{font:14px ui-monospace,monospace;color:var(--ink)}
.connection{display:flex;align-items:baseline;flex-wrap:wrap;gap:8px 24px;justify-content:space-between;
margin:22px 0 0;border-top:1px solid var(--line);padding-top:16px}
.connection h2{margin:0}
.connection a{font-size:14px;color:var(--gold);padding:10px 0;margin:0;border:0;background:transparent}
.connection a:hover{text-decoration:underline}
.empty{margin:0;padding:8px 0 18px;border-bottom:1px solid var(--line)}
.empty strong{display:block;font-size:17px;margin-bottom:3px}
@media(max-width:620px){
main{padding:0 18px}.choice,.device,.bulk{grid-template-columns:1fr;gap:10px}
button,a{width:100%}.fields{flex-direction:column;gap:12px}
.connection a{width:auto;text-align:left}
.recent li{grid-template-columns:minmax(0,1fr) auto;gap:3px 12px}
.recent time{font-size:13px}.recent span{grid-column:1}.recent b{grid-column:2;grid-row:1/3}
}
"""
STYLE_HASH = base64.b64encode(hashlib.sha256(CSS.encode()).digest()).decode()
MARK = ('<svg aria-hidden="true" viewBox="0 0 32 32" stroke="currentColor" stroke-width="1.8" '
        'stroke-linecap="round"><path d="M6 15v2m4-6v10m4-13v16m4-11v6m4-9v12m4-8v4"/></svg>')


def page(title, body, status=200, *, brand="Claude", destination="https://claude.ai"):
    policy = (
        f"default-src 'none'; style-src 'sha256-{STYLE_HASH}'; base-uri 'none'; "
        "frame-ancestors 'none'; form-action 'self'" + (f" {destination}" if destination else "")
    )
    return HTMLResponse(
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{escape(title)} · HenuBCI</title><style>{CSS}</style></head><body>'
        f'<header><b>{MARK}HenuBCI</b><span>{escape(brand)}</span></header>'
        f'<main><div class="eyebrow">账号与授权</div><h1>{escape(title)}</h1>{body}</main></body></html>',
        status, headers={**HEADERS, "Referrer-Policy": "same-origin", "Content-Security-Policy": policy},
    )


def view(title, body, *, target="", status=200):
    return page(title, body, status, brand="AI 接入中心", destination=target)


def _form(csrf):
    return f'<form method="post"><input type="hidden" name="csrf" value="{escape(csrf)}">'


DEVICE = '<label>设备备注（可选）<input name="device" maxlength="36" placeholder="例如，实验室电脑"></label>'
DURATION = ('<label>临时授权时长（分钟）<input type="number" name="minutes" '
            'min="15" max="480" value="60" required></label>')


def _account(name):
    return f"<p>当前成员　<strong>{escape(name)}</strong></p>"


def _choice(key, label, title, summary):
    return (f'<div class="choice"><div><h3>{title}</h3><p>{summary}</p></div>'
            f'<button name="choice" value="{key}">{label}</button></div>')


def consent(name, csrf, label, target, choices, remember):
    local = target.startswith(("http://127.0.0.1:", "http://localhost:", "http://[::1]:"))
    handoff = (
        '<p class="handoff">本机回调地址只用于把授权结果交给客户端。连接 MCP 时请使用接入页的服务地址。'
        '<br>看到 <bdi lang="en">Authentication complete</bdi> 后，关掉回调页，回到客户端新建对话。</p>'
        if local else ""
    )
    body = (_account(name) + f"<p>请求方　<strong>{escape(label)}</strong><br>回调地址　<bdi>{escape(target)}</bdi></p>"
            "<p>请核对客户端和回调地址。只允许自己发起的连接，首次建议选「仅允许查询」。</p>" + handoff
            + _form(csrf) + f'<div class="fields">{DEVICE}{DURATION}</div>'
            "<p><small>临时授权可选 15 至 480 分钟。退出网站后失效。同一客户端编号再次授权会替换原连接。"
            "需要时可在 AI 接入中心撤销。</small></p>")
    if remember:
        body += ('<label><input type="checkbox" name="remember" value="yes">仅查询时记住此设备，最长 30 天</label>'
                 '<small>仅基础查询和业务查询可记住设备。网站会话先到期时仍需重新连接。</small>')
    body += '<div class="choices">' + _choice(
        "read", "仅允许查询 · 2 项", "基础查询", "共享本人今日课程、地点和任务摘要。")
    if "library" in choices:
        body += _choice("library", "允许基础查询和知识库只读 · 7 项", "知识库查询",
                        "另可读取个人和共享文档名称、相关原文、引用及对比结果。仅临时授权，不能修改或转共享。")
    if "workspace" in choices:
        body += _choice("workspace", "允许业务查询 · 32 项", "业务查询",
                        "另可读取可见任务正文、成果、附件清单、成员与小组、课表与空闲、个人工作记录和消息。")
    if "draft" in choices:
        body += _choice("draft", "允许查询和生成草稿 · 5 项", "任务草稿",
                        "另可按姓名查询成员编号，生成任务预览并查询回执。发布须本人在另一会话独立登录确认。")
    if "full" in choices:
        body += _choice("full", "允许业务查询和草稿 · 63 项", "业务草稿",
                        "包含任务分工、提交、验收、重开、工作、课表覆盖、小组和消息变更。本人独立确认后才执行。")
    if "chat" in choices:
        body += _choice("chat", "允许对话布置 · 15 分钟", "业务查询和对话布置",
                        "固定 15 分钟，可直接发布新任务或公告并通知成员。核对摘要后再回复“确认”。"
                        "网站无法核实谁输入了回复，仅授权给你信任的客户端。")
    return view("允许客户端访问？", body + '</div><button name="choice" value="deny" formnovalidate>'
                '拒绝</button></form>', target=target)


@dataclass(frozen=True)
class Device:
    cid: str
    label: str
    device: str
    target: str
    permission: str
    expiry: int
    recent: deque


def manage(name, csrf, devices: list[Device], choices):
    body = [_account(name), f'<div class="connection"><h2>尚未到期的授权 · {len(devices)}</h2>'
            '<a href="/ai-connect">← 返回 AI 接入中心</a></div>']
    if devices:
        body.append("<p>下方时间均为北京时间。网站登录过期后，需要重新登录才能使用。"
                    "授权记录只说明已授予权限，在线状态请在客户端查看。</p>")
    else:
        body.append('<p class="empty"><strong>暂无授权</strong>在 AI 接入中心选择客户端，'
                    '根据提示完成授权。已过期或撤销的连接不会显示在这里。</p>')
    for row in devices:
        remark = f"<p>设备备注　{escape(row.device)}</p>" if row.device else ""
        when = datetime.fromtimestamp(row.expiry, ZONE)
        body.append(f'<div class="device"><div><h3>{escape(row.label)} · {escape(row.permission)}</h3>'
                    f'{remark}<small>{escape(row.target)}</small><small>最晚至 {when:%Y-%m-%d %H:%M}</small></div>'
                    + _form(csrf) + f'<button name="revoke" value="{escape(row.cid)}">撤销这个连接</button></form></div>')

    calls = nlargest(RECENT_LIMIT, (entry for row in devices for entry in row.recent))
    if calls:
        body.append(f'<h2>最近调用</h2><p>仅展示以上授权最近的 {RECENT_LIMIT} 次工具调用，不保存参数和内容。'
                    '撤销或到期会移除对应记录，网关重启后清空。</p>')
        body.append('<ul class="recent" aria-label="最近调用">')
        for timestamp, tool, result in calls:
            when = datetime.fromtimestamp(timestamp, ZONE)
            body.append(f'<li><time datetime="{when.isoformat()}">{when:%m-%d %H:%M:%S}</time>'
                        f'<span title="{escape(tool)}">{escape(ACTIVITY.get(tool, "准备操作草稿"))}</span>'
                        f'<b>{escape(result)}</b></li>')
        body.append("</ul>")
    else:
        body.append("<p><small>暂无调用记录。</small></p>")

    options = "".join(f'<option value="{key}">{escape(label)}</option>' for key, label in choices.items())
    body.append('<h2>个人访问令牌</h2><p>用于 DSH 等需要固定请求头的客户端。首次建议选「仅查询」。'
                '每人最多 5 个令牌，退出网站或网关重启后失效。</p>'
                '<p><small>基础查询包含今日课程和任务摘要。业务查询还可读取成员、小组、课表、任务、成果、'
                '附件清单、个人记录和消息。</small></p>')
    if "library" in choices:
        body.append('<p>选择知识库查询后，客户端还可读取本人和共享文档的名称、相关原文和引用。</p>')
    if "chat" in choices:
        body.append('<p>对话布置固定 15 分钟，可直接发布新任务或公告并通知成员。'
                    '网站无法核验对话原文，仅授权给你信任的客户端。</p>')
    else:
        body.append('<p>令牌没有直接执行权限。</p>')
    body.append(_form(csrf) + f'<div class="fields"><label>权限<select name="level">{options}</select></label>'
                f'{DEVICE}{DURATION}</div><button name="create_pat" value="yes">创建个人访问令牌</button></form>')
    body.append('<div class="bulk"><div><h2>撤销全部</h2><p>本人的所有客户端和待兑换授权会一起失效。'
                '撤销会阻止后续调用。已发出的确认仍可能完成，请到任务列表核实。</p></div>' + _form(csrf)
                + '<button name="revoke_all" value="yes">撤销全部连接和待兑换授权</button></form></div>')
    return view("我的 AI 授权", "".join(body))
