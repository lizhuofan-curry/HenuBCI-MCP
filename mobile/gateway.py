"""Opt-in, single-worker OAuth gateway. No change to Claude or mobile routing."""
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import quote, urlencode, urlsplit

from mcp.server.auth.provider import AuthorizationCode
from mcp.shared.auth import OAuthClientInformationFull
from starlette.responses import JSONResponse, RedirectResponse, Response

from .app import HEADERS
from .claude import create
from .claude_auth import (
    AS, PRM, TTL, Grant, Provider, digest, error, page, random_key, session,
)

AUTH = "/connect/oauth"
RESOURCE = "/connect/mcp"
HEALTHZ = "/healthz"
FLOW = "__Host-henu-connect"
READ = "personal:read"
BOTH = READ + " tasks:prepare"
WORKSPACE = READ + " workspace:read"
ALL = BOTH + " workspace:read workspace:prepare"
CHOICES = {"read": READ, "draft": BOTH, "workspace": WORKSPACE, "full": ALL}
LABELS = {READ: "仅查询", BOTH: "查询和生成草稿", WORKSPACE: "业务查询", ALL: "业务查询和草稿"}


async def courses(site, cookie, offset):
    data = (await site.request(cookie, "/api/my/workbench",
                               params={"section": "courses", "offset": offset}))["data"]
    total, rows = data["courses"], data["rows"]
    if (type(total) is not int or total < 0 or not isinstance(rows, list)
            or len(rows) != min(20, max(0, total - offset))):
        raise ValueError()
    items = [{k: r[k] for k in ("title", "location", "start", "finish")} for r in rows]
    end = offset + len(items)
    return {"day": data["day"], "timezone": "Asia/Shanghai", "courses": items,
            "nextOffset": end if end < total else None}


def view(title, body, *, target="", status=200):
    # same-origin preserves Origin on browser form POST without sending a
    # referrer to the external callback. Never accept Origin: null.
    return page(title, body, status, brand="AI 接入", destination=target)


# Shared upper bound with browser sessions. Never put credentials in client links.
DURATION = ('<label>有效分钟数（15–480）<input type="number" name="minutes" '
            'min="15" max="480" value="60" required></label>')


def duration(form, default="480"):
    value = form.get("minutes", default)
    if not re.fullmatch(r"[0-9]{2,3}", value) or not 15 <= int(value) <= 480:
        return None
    return 60 * int(value)


class MultiProvider(Provider):
    prefix = AUTH
    scopes = WORKSPACE

    def __init__(self, origin):
        super().__init__(origin)
        self.resource = origin + RESOURCE
        self.clients = {}
        self.temporary = {}
        self.choices = {k: v for k, v in CHOICES.items()
                        if set(v.split()) <= set(self.scopes.split())}
        self.registrations = []
        # HTTPS redirects must be configured by the operator, never downloaded.
        for key, value in json.loads(os.getenv("HENUBCI_PUBLIC_CLIENTS", "{}")).items():
            if (not re.fullmatch(r"[a-zA-Z0-9_-]{2,64}", key)
                    or not isinstance(value, str)
                    or not re.fullmatch(r"https://[a-z0-9][a-z0-9.-]*(?::[1-9][0-9]{0,4})?/[a-zA-Z0-9_./~-]*", value)
                    or urlsplit(value).port == 0 or ".." in value.split("/")):
                raise ValueError("客户端标识或回调不符合要求")
            self.clients[key] = value

    def grant_key(self, member, client):
        return member, client

    def cleanup(self):
        super().cleanup()
        for client, expiry in list(self.temporary.items()):
            if expiry < time.time():
                self.temporary.pop(client)
                self.clients.pop(client, None)

    def metadata(self, path):
        issuer = self.origin + AUTH
        if path == PRM + RESOURCE:
            return dict(resource=self.resource, authorization_servers=[issuer],
                        scopes_supported=self.scopes.split(), bearer_methods_supported=["header"])
        if path == AS + AUTH:
            return dict(issuer=issuer, authorization_endpoint=issuer + "/authorize",
                        token_endpoint=issuer + "/token", revocation_endpoint=issuer + "/revoke",
                        registration_endpoint=issuer + "/register",
                        response_types_supported=["code"], code_challenge_methods_supported=["S256"],
                        grant_types_supported=["authorization_code", "refresh_token"],
                        token_endpoint_auth_methods_supported=["none"],
                        revocation_endpoint_auth_methods_supported=["none"],
                        scopes_supported=self.scopes.split())

    async def register(self, req):
        if (req.headers.get("content-type", "").split(";")[0] != "application/json"
                or "authorization" in req.headers or "origin" in req.headers):
            return error("invalid_client_metadata")
        data = bytearray()
        async for chunk in req.stream():
            if len(data) + len(chunk) > 8192:
                return error(status=413)
            data.extend(chunk)
        try:
            obj = json.loads(data)
        except (ValueError, RecursionError):
            return error("invalid_client_metadata")
        if not isinstance(obj, dict) or obj.get("token_endpoint_auth_method", "none") != "none":
            return error("invalid_client_metadata")
        urls = obj.get("redirect_uris")
        if (not isinstance(urls, list) or len(urls) != 1 or not isinstance(urls[0], str)
                or not re.fullmatch(r"http://(?:127\.0\.0\.1|localhost|\[::1\]):[1-9]\d{3,4}/[a-zA-Z0-9_./~-]{0,120}", urls[0])):
            return error("invalid_redirect_uri")
        try:
            if urlsplit(urls[0]).port < 1024:
                return error("invalid_redirect_uri")
        except ValueError:
            return error("invalid_redirect_uri")
        now = time.monotonic()
        self.registrations = [t for t in self.registrations if now - t < 60]
        if len(self.temporary) >= 512 or len(self.registrations) >= 60:
            return error("temporarily_unavailable", 429)
        self.registrations.append(now)
        cid = "native-" + random_key()
        self.clients[cid] = urls[0]
        self.temporary[cid] = time.time() + TTL + 900
        client = await self.get_client(cid)
        return JSONResponse(client.model_dump(mode="json", exclude_none=True), 201, headers=HEADERS)

    async def get_client(self, client_id):
        if client_id in self.clients:
            return OAuthClientInformationFull(
                client_id=client_id, redirect_uris=[self.clients[client_id]],
                token_endpoint_auth_method="none", grant_types=["authorization_code", "refresh_token"],
                response_types=["code"], scope=self.scopes)

    def start(self, req):
        q = req.query_params
        client = q.get("client_id")
        if (len(q.multi_items()) != len(q) or client not in self.clients
                or q.get("redirect_uri") != self.clients[client]
                or q.get("response_type") != "code" or q.get("resource") != self.resource
                or q.get("code_challenge_method") != "S256"
                or not re.fullmatch(r"[A-Za-z0-9_-]{43}", q.get("code_challenge", ""))
                or not re.fullmatch(r"[!-~]{1,1024}", q.get("state", ""))):
            return error()
        scopes = set(q.get("scope", READ).split())
        if READ not in scopes or not scopes <= set(self.scopes.split()):
            return error("invalid_scope")
        if len(self.flows) >= 512:
            return error("temporarily_unavailable", 429)
        nonce = random_key()
        self.flows[nonce] = (time.time() + 600, client, q["state"], q["code_challenge"], scopes)
        out = RedirectResponse(AUTH + "/consent", 303, headers=HEADERS)
        out.set_cookie(FLOW, nonce, secure=True, httponly=True, samesite="lax", max_age=600)
        return out

    def valid_token_scope(self, form):
        if "scope" not in form:
            return True
        scopes = set(form["scope"].split())
        if form.get("grant_type") == "refresh_token":
            key = digest(form.get("refresh_token", ""))
            return all(scopes == set(g.scope.split()) for g in self.grants.values() if g.refresh == key)
        row = self.codes.get(digest(form.get("code", "")))
        return bool(row and scopes == set(row[2].scope.split()))

    async def token(self, req, form, check):
        if form.get("resource") != self.resource:
            return error("invalid_target")
        if form.get("grant_type") == "authorization_code":
            key = digest(form.get("code", ""))
            row = self.codes.get(key)
            if not row or row[2].client != form.get("client_id"):
                return error("invalid_grant")
            if not await check(row[2].cookie):
                self.codes.pop(key, None)
                return error("invalid_grant")
        return await super().token(req, form, check)

    def new_pat(self, form, member, cookie):
        lifetime = duration(form, "")
        level = form.get("level")
        if (level not in self.choices or not lifetime or set(form) != {"csrf", "level", "minutes", "create_pat"}
                or form["create_pat"] != "yes"):
            return error()
        if (len(self.grants) + len(self.codes) >= 256
                or sum(m == member and cid.startswith("pat:") for m, cid in self.grants) >= 5):
            return view("令牌数量已达上限", "请先撤销不用的连接。", status=429)
        # ':' cannot occur in registered client IDs. No OAuth client or refresh token.
        cid = "pat:" + random_key()[:12]
        value = random_key()
        until = int(time.time()) + lifetime
        self.grants[member, cid] = Grant(member, cookie, cid, until, scope=CHOICES[level],
                                         access=digest(value), expires=until)
        return view("个人访问令牌 · 仅显示一次",
                    f"<p>{cid} · {LABELS[CHOICES[level]]} · {lifetime // 60} 分钟</p>"
                    "<p>只在可信客户端的密钥管理器中保存。勿粘贴到聊天、链接或共享配置。</p>"
                    f"<code>{value}</code><p>仅用于本站 /connect/mcp 的 Bearer 请求头。退出网站或重启服务后失效。</p>"
                    f'<a href="{AUTH}/manage">返回管理</a>')

    async def browser(self, req, site, form):
        manage = req.url.path == AUTH + "/manage"
        nonce = req.cookies.get(FLOW)
        flow = self.flows.get(nonce)
        if not manage and (not flow or flow[1] not in self.clients):
            return view("连接请求已失效", "请从客户端重新连接。", status=400)
        cookie = session(req)
        identity = await site.identity(cookie) if cookie else None
        if not identity:
            return view("请先登录网站", '<a href="/login?next=' + quote(req.url.path, safe="") + '">登录成员账号</a>')
        member, name = identity
        key = (digest(cookie), "manage" if manage else nonce)
        if form is None:
            if len(self.forms) >= 1024:
                return error("temporarily_unavailable", 429)
            csrf = random_key()
            self.forms[key] = (time.time() + 600, csrf)
            intro = f"<p>当前成员　<strong>{escape(name)}</strong></p>"
            hidden = f'<form method="post"><input type="hidden" name="csrf" value="{csrf}">'
            if manage:
                rows = []
                for (owner, cid), grant in self.grants.items():
                    if owner != member:
                        continue
                    label = "本机应用" if cid in self.temporary else escape(cid)
                    permission = LABELS[grant.scope]
                    until = datetime.fromtimestamp(grant.until, timezone(timedelta(hours=8)))
                    rows.append(f"<p>{label} · {permission}<br>{escape(self.clients.get(cid, '个人访问令牌'))}</p>"
                                f"<small>授权最晚至 {until:%m-%d %H:%M} 北京时间</small>" + hidden +
                                f'<button name="revoke" value="{escape(cid)}">撤销这个连接</button></form>')
                options = "".join(f'<option value="{k}">{LABELS[v]}</option>' for k, v in self.choices.items())
                personal = ("<h2>兼容不支持 OAuth 的客户端</h2><p>每人最多 5 个令牌。退出网站或服务重启即失效。"
                            "基础查询包含今日课程与任务摘要。业务查询还包含成员、小组、课表、成果、附件清单、个人记录和消息。"
                            "令牌没有执行权限。</p>" + hidden +
                            f'<label>权限<select name="level">{options}</select></label><br>' + DURATION +
                            '<button name="create_pat" value="yes">创建个人访问令牌</button></form>')
                return view("我的 AI 授权", intro + ("".join(rows) or "暂无有效连接") +
                            hidden + '<button name="revoke_all" value="yes">撤销全部连接和待兑换授权</button></form>' + personal)
            _, client, _, _, scopes = flow
            target = self.clients[client]
            label = "本机应用，身份未经验证" if client in self.temporary else client
            draft = ('<button name="choice" value="draft">允许查询和生成草稿 · 5 项</button>'
                     if "tasks:prepare" in scopes else "")
            extra = ""
            if "workspace:read" in scopes:
                extra = ("<p>业务查询还共享可见任务正文、成果、附件清单、成员与小组、课表与空闲、个人工作记录和消息。</p>"
                         '<button name="choice" value="workspace">允许业务查询 · 32 项</button>')
                if set(ALL.split()) <= set(scopes):
                    extra += ("<p>业务草稿包括任务分工、提交、验收、重开、工作、课表覆盖、小组和消息变更。"
                              "每份或整组草稿都需本人独立确认，客户端没有执行权限。</p>"
                              '<button name="choice" value="full">允许业务查询和草稿 · 63 项</button>')
            return view("允许客户端访问？", intro + f"<p>{escape(label)}<br>{escape(target)}</p>"
                        "<p>仅在你刚刚发起连接且信任此客户端时继续。只读会共享本人的今日课程、地点和任务摘要。</p>"
                        + ("<p>草稿权限还可按姓名查询成员编号，生成任务预览并查询回执。发布须本人在另一会话独立登录确认。</p>" if draft else "")
                        + "<small>最长 8 小时，退出网站后失效。可在 AI 接入中心撤销。</small>"
                        + hidden + DURATION + '<button name="choice" value="read">仅允许查询 · 2 项</button>'
                        + draft + extra + '<button name="choice" value="deny" formnovalidate>拒绝</button></form>', target=target)
        expected = self.forms.pop(key, None)
        if not expected or expected[0] <= time.time() or expected[1] != form.get("csrf"):
            return error("access_denied", 403)
        if manage:
            if "create_pat" in form:
                return self.new_pat(form, member, cookie)
            all_clients = form.get("revoke_all") == "yes"
            cid = form.get("revoke")
            if not all_clients and (member, cid) not in self.grants:
                return error()
            for m, c in list(self.grants):
                if m == member and (all_clients or c == cid):
                    del self.grants[m, c]
            for code, (_, _, g) in list(self.codes.items()):
                if g.member == member and (all_clients or g.client == cid):
                    del self.codes[code]
            return view("已撤销", "未发布的草稿仍须本人核对，未确认会自动过期。")
        expires, client, state, challenge, scopes = flow
        choice = form.get("choice")
        if (self.flows.pop(nonce, None) != flow or expires <= time.time()
                or client not in self.clients
                or (choice != "deny" and (choice not in self.choices or not set(CHOICES[choice].split()) <= set(scopes)))):
            return error()
        target = self.clients[client]
        result = {"state": state}
        if choice == "deny":
            result["error"] = "access_denied"
        else:
            if len(self.codes) + len(self.grants) >= 256:
                return error("temporarily_unavailable", 429)
            lifetime = duration(form)
            if not lifetime:
                return error()
            for old, (_, _, g) in list(self.codes.items()):
                if (g.member, g.client) == (member, client):
                    del self.codes[old]
            scope = CHOICES[choice]
            grant = Grant(member, cookie, client, int(time.time()) + lifetime, scope=scope)
            if client in self.temporary:
                self.temporary[client] = max(self.temporary[client], grant.until + 120)
            code = random_key()
            item = AuthorizationCode(code=code, scopes=scope.split(), expires_at=time.time() + 90,
                                     client_id=client, code_challenge=challenge, redirect_uri=target,
                                     redirect_uri_provided_explicitly=True, resource=self.resource)
            self.codes[digest(code)] = (item.expires_at, item, grant)
            result["code"] = code
        out = RedirectResponse(target + "?" + urlencode(result), 303, headers=HEADERS)
        out.delete_cookie(FLOW, secure=True, httponly=True)
        return out


class DraftProvider(MultiProvider):
    """Explicit opt-in, never enables direct execution."""
    scopes = ALL


def health_payload(*, drafts: bool = False):
    """Minimal readiness payload for local/container probes (no secrets or user data)."""
    return {
        "status": "ok",
        "service": "henubci-mcp-gateway",
        "mode": "drafts" if drafts else "read_only",
        "resource": RESOURCE,
    }


def with_healthz(app, *, drafts: bool = False):
    """Wrap the gateway ASGI app to serve GET/HEAD /healthz without altering other routes."""
    async def wrapped(scope, receive, send):
        if scope["type"] == "http" and scope.get("path") == HEALTHZ:
            method = scope.get("method", "GET")
            if method == "GET":
                response = JSONResponse(health_payload(drafts=drafts), status_code=200, headers=HEADERS)
                return await response(scope, receive, send)
            if method == "HEAD":
                response = Response(status_code=200, headers=HEADERS, media_type="application/json")
                return await response(scope, receive, send)
            response = Response(status_code=405, headers={**HEADERS, "Allow": "GET, HEAD"})
            return await response(scope, receive, send)
        return await app(scope, receive, send)

    return wrapped


def factory():
    provider = DraftProvider if os.getenv("MCP_GATEWAY_DRAFTS") == "1" else MultiProvider
    app = create(os.environ["PUBLIC_HOST"], provider=provider)
    return with_healthz(app, drafts=provider is DraftProvider)
