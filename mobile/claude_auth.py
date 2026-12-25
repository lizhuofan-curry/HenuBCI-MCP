"""Single-worker OAuth provider for one pinned public client and one MCP resource."""

import hashlib
import re
import secrets
import time
from dataclasses import dataclass, field
from html import escape
from urllib.parse import quote, urlencode

from mcp.server.auth.handlers.token import TokenHandler
from mcp.server.auth.middleware.client_auth import ClientAuthenticator
from mcp.server.auth.provider import AuthorizationCode, RefreshToken, TokenError
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from .app import HEADERS, SESSION

CIMD = "https://claude.ai/oauth/mcp-oauth-client-metadata"
CLIENTS = (CIMD, "henubci-claude")
CALLBACK = "https://claude.ai/api/mcp/auth_callback"
SCOPE = "tasks:assist"
FLOW = "__Host-henu-claude"
AUTH = "/ai/oauth"
RESOURCE = "/ai/mcp"
PRM = "/.well-known/oauth-protected-resource"
AS = "/.well-known/oauth-authorization-server"
TTL = 8 * 3600


def random_key():
    return secrets.token_urlsafe(32)


def digest(value):
    return hashlib.sha256(value.encode()).digest()


def session(req):
    found = [
        v.strip()
        for line in req.headers.getlist("cookie")
        for v in line.split(";")
        if v.strip().startswith(SESSION + "=")
    ]
    if len(found) == 1 and re.fullmatch(r"[a-zA-Z0-9%._~+=/-]{1,2048}", found[0].split("=", 1)[1]):
        return found[0]
    return ""


def error(kind="invalid_request", status=400):
    return JSONResponse({"error": kind}, status, headers=HEADERS)


def page(title, body, status=200, *, brand="Claude", destination="https://claude.ai"):
    policy = (
        "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; "
        "frame-ancestors 'none'; form-action 'self'"
        + (f" {destination}" if destination else "")
    )
    return HTMLResponse(
        f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · HenuBCI</title>
<style>
*{{box-sizing:border-box}}body{{background:#f1f6f4;color:#173a33;font:16px/1.65 system-ui;margin:0}}
main{{max-width:500px;margin:6vh auto;padding:24px;background:white;border-radius:20px;overflow-wrap:anywhere}}
header{{color:#11614e;font-weight:600}}h1{{font-size:24px}}small{{color:#546d64}}
button,a{{display:block;text-align:center;text-decoration:none;margin:14px 0;padding:12px;border:0;
border-radius:12px;color:white;background:#11604f;width:100%;font:inherit;font-weight:600}}
button[value=deny]{{background:#edf4f1;color:#26443b}}
</style><main><header>HenuBCI　/　{brand}</header><h1>{title}</h1>{body}</main></html>""",
        status,
        headers={**HEADERS, "Referrer-Policy": "same-origin", "Content-Security-Policy": policy},
    )


@dataclass
class Grant:
    member: str
    cookie: str = field(repr=False)
    client: str
    until: int
    scope: str = SCOPE
    access: bytes = b""
    expires: int = 0
    refresh: bytes = b""
    spent: set = field(default_factory=set)
    drafts: dict = field(default_factory=dict)
    operations: dict = field(default_factory=dict, repr=False)


class Provider:
    def __init__(self, origin):
        self.origin = origin
        self.resource = origin + RESOURCE
        self.tokens = TokenHandler(self, ClientAuthenticator(self))
        self.flows = {}
        self.codes = {}
        self.grants = {}
        self.forms = {}

    clients = dict.fromkeys(CLIENTS, CALLBACK)

    def grant_key(self, member, client):
        return member

    def valid_token_scope(self, form):
        return form.get("scope", SCOPE) == SCOPE

    def cleanup(self):
        now = time.time()
        for table in (self.flows, self.codes, self.forms):
            for key, value in list(table.items()):
                if value[0] <= now:
                    del table[key]
        for key, grant in list(self.grants.items()):
            if grant.until <= now:
                del self.grants[key]

    def metadata(self, path):
        if path in (PRM, PRM + RESOURCE):
            return {
                "resource": self.resource,
                "authorization_servers": [self.origin],
                "scopes_supported": [SCOPE],
                "bearer_methods_supported": ["header"],
            }
        if path == AS:
            base = self.origin + AUTH
            return {
                "issuer": self.origin,
                "authorization_endpoint": base + "/authorize",
                "token_endpoint": base + "/token",
                "revocation_endpoint": base + "/revoke",
                "response_types_supported": ["code"],
                "grant_types_supported": ["authorization_code", "refresh_token"],
                "token_endpoint_auth_methods_supported": ["none"],
                "revocation_endpoint_auth_methods_supported": ["none"],
                "code_challenge_methods_supported": ["S256"],
                "scopes_supported": [SCOPE],
                "client_id_metadata_document_supported": True,
            }

    async def get_client(self, client_id):
        if client_id in CLIENTS:
            return OAuthClientInformationFull(
                client_id=client_id,
                redirect_uris=[CALLBACK],
                token_endpoint_auth_method="none",
                grant_types=["authorization_code", "refresh_token"],
                scope=SCOPE,
            )

    def start(self, req):
        q = req.query_params
        if (
            len(q.multi_items()) != len(q)
            or q.get("client_id") not in CLIENTS
            or q.get("redirect_uri") != CALLBACK
            or q.get("response_type") != "code"
            or q.get("resource", self.resource) != self.resource
            or q.get("code_challenge_method") != "S256"
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", q.get("code_challenge", ""))
            or not re.fullmatch(r"[!-~]{1,1024}", q.get("state", ""))
        ):
            return error()
        if q.get("scope", SCOPE) != SCOPE:
            return error("invalid_scope")
        if len(self.flows) >= 512:
            return error("temporarily_unavailable", 429)
        nonce = random_key()
        self.flows[nonce] = (time.time() + 600, q["client_id"], q["state"], q["code_challenge"])
        out = RedirectResponse(AUTH + "/consent", 303, headers=HEADERS)
        out.set_cookie(FLOW, nonce, secure=True, httponly=True, samesite="lax", max_age=600)
        return out

    async def browser(self, req, site, form):
        manage = req.url.path == AUTH + "/manage"
        nonce = req.cookies.get(FLOW)
        flow = self.flows.get(nonce)
        if not manage and not flow:
            return page("连接请求已失效", "请回到 Claude 重新连接。", 400)
        cookie = session(req)
        identity = await site.identity(cookie) if cookie else None
        if not identity:
            return page(
                "请先登录网站",
                f"<p>使用本人 HenuBCI 成员账号登录，再核对授权。</p>"
                f'<a href="/login?next={quote(req.url.path, safe="")}">登录 HenuBCI</a>',
            )
        member, name = identity
        key = (digest(cookie), "manage" if manage else nonce)
        if form is None:
            csrf = random_key()
            if len(self.forms) >= 1024:
                return error("temporarily_unavailable", 429)
            self.forms[key] = (time.time() + 600, csrf)
            intro = f"<p>当前成员　<strong>{escape(name)}</strong></p>"
            hidden = f'<form method="post"><input type="hidden" name="csrf" value="{csrf}">'
            if manage:
                return page(
                    "管理 Claude 授权",
                    intro
                    + ("授权有效" if member in self.grants else "当前没有有效授权")
                    + hidden
                    + '<button name="choice" value="revoke">撤销此账号的 Claude 授权</button></form>',
                )
            return page(
                "允许 Claude 协助处理任务？",
                intro
                + "<p>Claude 可读取本人待交、24 小时内截止和待验收的任务摘要，按完整姓名匹配成员，生成指定成员的任务预览并查询回执。</p>"
                "<p>任务标题、截止时间和匹配的成员姓名、编号会发送给 Claude。仅在允许分享这些数据时继续。</p>"
                "<p>发布必须由本人在另一浏览器会话登录并确认。Claude 无法代为确认。</p>"
                "<small>授权最长 8 小时。退出当前网站会话或在 /ai/oauth/manage 撤销后失效。新授权将替换旧授权。</small>"
                + hidden
                + '<button name="choice" value="allow">同意并连接 Claude</button>'
                '<button name="choice" value="deny">不允许</button></form>',
            )
        expected = self.forms.get(key)
        if not expected or expected[0] <= time.time() or expected[1] != form.get("csrf"):
            return error("access_denied", 403)
        del self.forms[key]
        choice = form.get("choice")
        if manage and choice == "revoke":
            self.grants.pop(member, None)
            for code, (_, _, grant) in list(self.codes.items()):
                if grant.member == member:
                    del self.codes[code]
            return page(
                "已撤销授权", "Claude 无法再查询或生成预览。已有网站预览仍需本人确认，未确认将自动过期。"
            )
        if (
            manage
            or choice not in ("allow", "deny")
            or self.flows.pop(nonce, None) != flow
            or flow[0] <= time.time()
        ):
            return error()
        _, client, state, challenge = flow
        result = {"state": state}
        if choice == "deny":
            result["error"] = "access_denied"
        else:
            if len(self.codes) >= 256 or len(self.grants) >= 256:
                return error("temporarily_unavailable", 429)
            # Only the most recent consent can become an active grant.
            for old, (_, _, prior) in list(self.codes.items()):
                if prior.member == member:
                    del self.codes[old]
            code = random_key()
            grant = Grant(member, cookie, client, int(time.time()) + TTL)
            expiry = time.time() + 90
            item = AuthorizationCode(
                code=code,
                scopes=[SCOPE],
                expires_at=expiry,
                client_id=client,
                code_challenge=challenge,
                redirect_uri=CALLBACK,
                redirect_uri_provided_explicitly=True,
                resource=self.resource,
            )
            self.codes[digest(code)] = (expiry, item, grant)
            result["code"] = code
        out = RedirectResponse(CALLBACK + "?" + urlencode(result), 303, headers=HEADERS)
        out.delete_cookie(FLOW, secure=True, httponly=True)
        return out

    async def load_authorization_code(self, client, code):
        row = self.codes.get(digest(code))
        if row and row[2].client == client.client_id:
            return row[1]

    async def exchange_authorization_code(self, client, authorization_code):
        row = self.codes.pop(digest(authorization_code.code), None)
        if not row or row[0] <= time.time() or row[2].client != client.client_id:
            raise TokenError("invalid_grant")
        grant = row[2]
        self.grants[self.grant_key(grant.member, grant.client)] = grant
        return self.issue(grant)

    def issue(self, grant):
        access, refresh = random_key(), random_key()
        ttl = min(600, grant.until - int(time.time()))
        if ttl <= 0:
            raise TokenError("invalid_grant")
        grant.access, grant.refresh = digest(access), digest(refresh)
        grant.expires = int(time.time()) + ttl
        return OAuthToken(access_token=access, refresh_token=refresh, expires_in=ttl, scope=grant.scope)

    async def load_refresh_token(self, client, refresh_token):
        key = digest(refresh_token)
        for grant in list(self.grants.values()):
            if client.client_id != grant.client:
                continue
            if key in grant.spent:
                self.grants.pop(self.grant_key(grant.member, grant.client), None)
                return None
            if key == grant.refresh:
                return RefreshToken(
                    token=refresh_token,
                    client_id=grant.client,
                    scopes=grant.scope.split(),
                    expires_at=grant.until,
                    subject=grant.member,
                    resource=self.resource,
                )

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        grant = self.grants.get(self.grant_key(refresh_token.subject, client.client_id))
        if not grant or grant.client != client.client_id or grant.refresh != digest(refresh_token.token):
            raise TokenError("invalid_grant")
        if len(grant.spent) >= 256:
            raise TokenError("invalid_grant")
        grant.spent.add(grant.refresh)
        return self.issue(grant)

    async def token(self, req, form, check):
        if form.get("client_id") not in self.clients or "client_secret" in form:
            return error("invalid_client")
        if form.get("resource", self.resource) != self.resource:
            return error("invalid_target")
        if not self.valid_token_scope(form):
            return error("invalid_scope")
        if form.get("grant_type") == "authorization_code":
            if form.get("redirect_uri") != self.clients[form["client_id"]] or not re.fullmatch(
                r"[A-Za-z0-9._~-]{43,128}", form.get("code_verifier", "")
            ):
                return error()
        elif form.get("grant_type") == "refresh_token":
            key = digest(form.get("refresh_token", ""))
            for grant in list(self.grants.values()):
                if grant.client == form["client_id"] and key == grant.refresh:
                    if not await check(grant.cookie):
                        if self.grants.get(self.grant_key(grant.member, grant.client)) is grant:
                            del self.grants[self.grant_key(grant.member, grant.client)]
                        return error("invalid_grant")
                    break
        # Delegate public client authentication, redirect and PKCE verification to the MCP SDK.
        response = await self.tokens.handle(req)
        return response if response.status_code == 200 else error("invalid_grant")

    def revoke(self, form):
        if not form.get("token") or form.get("client_id") not in self.clients:
            return error()
        key = digest(form["token"])
        for member, grant in list(self.grants.items()):
            if grant.client == form["client_id"] and (
                key in (grant.refresh, grant.access) or key in grant.spent
            ):
                del self.grants[member]
        return Response(headers=HEADERS)

    def access(self, req):
        auth = req.headers.getlist("authorization")
        if len(auth) != 1 or not re.fullmatch(r"(?i:Bearer) [A-Za-z0-9_-]{43}", auth[0]):
            return None
        key = digest(auth[0][7:])
        return next(
            (g for g in self.grants.values() if g.access == key and g.expires > time.time()), None
        )
