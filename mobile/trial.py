"""One-process, in-memory timer for the isolated local fixture only.

Client names are self-reported. A match is diagnostic data, never evidence
that a person completed the task unaided. The RC2 loopback fixture alone
prints anonymous start/end timings for the local operator.
"""
import asyncio
import json
import math
import os
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from . import claude, gateway
from .app import HEADERS
from .claude_auth import digest, session

PAGE = Path(__file__).with_name("trial.html").read_text(encoding="utf-8")
CLIENTS = {
    "antigravity": "反重力", "antigravity-mcp-client": "反重力",
    "codex": "Codex", "codex-cli": "Codex", "codex-mcp-client": "Codex",
    "dsh": "DSH", "dsh-mcp-client": "DSH", "@deepseek-ai/dsh-mcp-client": "DSH",
}
LIMIT = 65536
TTL = 900
RC2_HOST = "127.0.0.1:36443"
MAX_SESSIONS = 64
MAX_RESULTS = 24
JOURNAL = Path("/tmp/rc2-trial.jsonl")


@dataclass
class Run:
    client: str
    attempt: int = 1
    started: float = field(default_factory=lambda: time.monotonic())
    wall_start: float = field(default_factory=lambda: time.time())
    id: str = field(default_factory=lambda: secrets.token_hex(16))
    receipt: str = field(default_factory=lambda: secrets.token_hex(8))
    query_ms: int | None = None
    flows: set = field(default_factory=set, repr=False)
    forms: dict = field(default_factory=dict, repr=False)

    def elapsed(self):
        # Some monotonic clocks pause during sleep. A wall-clock adjustment
        # must never shorten the measured time.
        return math.ceil(max(time.monotonic() - self.started, time.time() - self.wall_start, 0) * 1000)

    def result(self, action, browser_ms, received_ms=None):
        # A slow authorization check must not add time or count a late query.
        cutoff = self.elapsed() if received_ms is None else received_ms
        elapsed = max(cutoff, browser_ms)
        query = self.query_ms if self.query_ms is not None and self.query_ms <= cutoff else None
        if action == "abort":
            state = "aborted"
        elif action == "expire":
            state = "expired"
        elif query is None:
            state = "unverified"
        else:
            state = "within_limit" if elapsed <= 30000 else "over_limit"
        return {"client": self.client, "attempt": self.attempt, "elapsedMs": elapsed, "queryMs": query,
                "state": state, "source": "local_fixture"}

    def observe(self, clients, raw_call, raw_reply):
        try:
            call, reply = json.loads(raw_call), json.loads(raw_reply)
            if (call["jsonrpc"] != "2.0" or reply["jsonrpc"] != "2.0" or "error" in reply
                    or type(call["id"]) is not type(reply["id"]) or call["id"] != reply["id"]
                    or type(call["id"]) not in (str, int)):
                return
            params, result = call["params"], reply["result"]
            if call["method"] == "initialize":
                server, client = result["serverInfo"], params["clientInfo"]
                if all(isinstance(item[k], str) and item[k] for item in (server, client)
                       for k in ("name", "version")):
                    clients.add(CLIENTS.get(client["name"].lower()))
                return
            if (call["method"] != "tools/call" or params["name"] != "get_today_courses"
                    or clients != {self.client} or result.get("isError") or self.query_ms is not None):
                return
            data = result["structuredContent"]
            course, = data["courses"]
            if ("error" not in data and data["timezone"] == "Asia/Shanghai"
                    and course["title"] == "模拟课-demo101" and course["location"] == "模拟教室"):
                self.query_ms = self.elapsed()
        except (KeyError, ValueError, TypeError, AttributeError, RecursionError):
            return  # Incomplete or incompatible responses are never scored.


class TrialProvider(gateway.MultiProvider):
    scopes = gateway.READ

    def __init__(self, origin):
        super().__init__(origin)
        self.runs = {}
        self.history = {}

    def report(self, event, run, result=None):
        if self.origin == "https://" + RC2_HOST:
            record = dict(receipt=run.receipt, event=event, client=run.client, attempt=run.attempt,
                          state=result["state"] if result else "running",
                          elapsedMs=result["elapsedMs"] if result else 0,
                          queryMs=result["queryMs"] if result else None)
            line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
            journal = os.getenv("RC2_TRIAL_JOURNAL") == "1"
            if journal:
                # Single worker, synchronous append before acknowledging either transition.
                data = (line + "\n").encode()
                fd = os.open(JOURNAL, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
                try:
                    size = os.fstat(fd).st_size
                    if os.write(fd, data) != len(data):
                        os.ftruncate(fd, size)
                        raise OSError("Incomplete trial record")
                finally:
                    os.close(fd)
            try:
                print("RC2_TRIAL", line, flush=True)
            except OSError:
                if not journal:
                    raise

    def complete(self, key, action, browser_ms=0, cutoff=None):
        run = self.runs[key]
        result = run.result(action, browser_ms, cutoff)
        if self.origin == "https://" + RC2_HOST:
            result["receipt"] = run.receipt
        self.report("end", run, result)
        del self.runs[key]
        rows = self.history[key]
        rows.append(result)
        if len(rows) > MAX_RESULTS:
            # Keep both the first attempt and most recent result per client.
            latest = {row["client"]: i for i, row in enumerate(rows)}
            rows.pop(next(i for i, row in enumerate(rows)
                          if row["attempt"] > 1 and latest[row["client"]] != i))
        return result

    def expire(self, key):
        run = self.runs.get(key)
        if run and run.elapsed() > TTL * 1000:
            self.complete(key, "expire", cutoff=TTL * 1000)

    def current(self, cookie):
        key = digest(cookie)
        self.expire(key)
        return self.runs.get(key)

    def start(self, req):
        run = self.current(session(req))
        previous = set(self.flows)
        response = super().start(req)
        if run:
            run.flows.intersection_update(self.flows)
            run.flows.update(self.flows.keys() - previous)
        return response

    def bind(self, grant, form):
        run = self.current(grant.cookie)
        if run and run.forms.pop(digest(form.get("csrf", "")), None):
            grant.trial_id = run.id
            grant.trial_clients = set()

    def new_pat(self, form, member, cookie):
        # This issuer is synchronous. Only bind the PAT created by this form.
        previous = set(self.grants)
        response = super().new_pat(form, member, cookie)
        for key in self.grants.keys() - previous:
            self.bind(self.grants[key], form)
        return response

    async def browser(self, req, site, form):
        cookie = session(req)
        run = self.current(cookie)
        response = await super().browser(req, site, form)
        if not run or self.current(cookie) is not run:
            return response
        if form is None and response.status_code == 200:
            manage = req.url.path == gateway.AUTH + "/manage"
            nonce = req.cookies.get(gateway.FLOW)
            key = (digest(cookie), "manage" if manage else nonce)
            if key in self.forms and (manage or nonce in run.flows):
                run.forms = {digest(csrf): True for k, (_, csrf) in self.forms.items()
                             if k[0] == key[0] and digest(csrf) in run.forms}
                run.forms[digest(self.forms[key][1])] = True
        elif form and response.status_code == 303:
            # The redirect identifies this exact issuance even with other
            # authorizations in flight. Never retain the code or callback URL.
            query = parse_qs(urlsplit(response.headers["location"]).query)
            entry = self.codes.get(digest(query.get("code", [""])[0]))
            if entry and entry[2].cookie == cookie:
                self.bind(entry[2], form)
        return response

    async def measure(self, req, receive, send, app):
        grant = self.access(req)
        run = self.current(grant.cookie) if grant else None
        if not run or getattr(grant, "trial_id", None) != run.id:
            return await app(req.scope, receive, send)
        incoming, outgoing = bytearray(), bytearray()
        status = None

        async def read():
            part = await receive()
            if part["type"] == "http.request":
                incoming.extend(part.get("body", b"")[:LIMIT + 1 - len(incoming)])
            return part

        async def write(part):
            nonlocal status
            if part["type"] == "http.response.start":
                status = part["status"]
            await send(part)
            if status == 200 and part["type"] == "http.response.body":
                outgoing.extend(part.get("body", b"")[:LIMIT + 1 - len(outgoing)])
                if (not part.get("more_body") and max(len(incoming), len(outgoing)) <= LIMIT
                        and self.current(grant.cookie) is run and self.access(req) is grant):
                    run.observe(grant.trial_clients, incoming, outgoing)

        return await app(req.scope, read, write)

    async def page(self, req, site):
        def stop(status):
            return Response(status_code=status, headers=HEADERS)

        action = req.url.path
        if (req.headers.getlist("host") != [self.origin[8:]] or req.scope["query_string"]
                or "authorization" in req.headers):
            return stop(403)
        if action not in ("/__trial", "/__trial/start", "/__trial/end", "/__trial/state"):
            return stop(404)
        post = action.endswith(("/start", "/end"))
        if req.method != ("POST" if post else "GET"):
            return stop(405)
        if post and (req.headers.getlist("origin") != [self.origin]
                     or req.headers.getlist("content-type") != ["application/json"]):
            return stop(403)
        cookie = session(req)
        if action.endswith("/start"):
            started, wall_start = time.monotonic(), time.time()
        submitted = self.current(cookie) if action.endswith("/end") else None
        cutoff = submitted.elapsed() if submitted else None
        had_query = submitted and submitted.query_ms is not None
        try:
            # The timer needs membership, never names. Check it on every request
            # without consuming a second /api/auth/get-session rate-limit slot.
            async with asyncio.timeout(6):
                active = bool(cookie) and await site.active(cookie)
        except claude.SITE_ERRORS:
            return stop(503)
        if not active:
            if action == "/__trial":
                return RedirectResponse("/login?next=/__trial", 303, headers=HEADERS)
            return stop(401)
        if action == "/__trial":
            nonce = secrets.token_hex(16)
            policy = (f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
                      "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            return HTMLResponse(PAGE.replace("TRIAL_NONCE", nonce),
                                headers={**HEADERS, "Content-Security-Policy": policy})
        if post:
            try:
                raw = bytearray()
                async for chunk in req.stream():
                    if len(raw) + len(chunk) > 512:
                        return stop(413)
                    raw.extend(chunk)
                body = json.loads(raw)
            except ValueError:
                return stop(400)
            if not isinstance(body, dict):
                return stop(400)
        run = self.current(cookie)
        key = digest(cookie)
        if action.endswith("/start"):
            if set(body) != {"client"} or body["client"] not in CLIENTS.values():
                return stop(400)
            if run:
                return stop(409)
            for other in list(self.runs):
                self.expire(other)
            if len(self.runs) >= MAX_SESSIONS:
                return stop(429)
            if key not in self.history and len(self.history) >= MAX_SESSIONS:
                del self.history[next(k for k in self.history if k not in self.runs)]
            rows = self.history.setdefault(key, [])
            attempt = 1 + max((r["attempt"] for r in rows if r["client"] == body["client"]), default=0)
            run = Run(body["client"], attempt, started, wall_start)
            self.report("start", run)
            self.runs[key] = run
        elif action.endswith("/end"):
            if (set(body) != {"id", "action", "browserMs"} or body["action"] not in ("finish", "abort")
                    or type(body["browserMs"]) is not int or not 0 <= body["browserMs"] <= 86400000):
                return stop(400)
            if not run or run is not submitted or run.id != body["id"]:
                return stop(409)
            # A query may have completed during the membership check, even in
            # the same rounded millisecond as the end request.
            if not had_query:
                run.query_ms = None
            result = self.complete(key, body["action"], body["browserMs"], cutoff)
            return JSONResponse(result, headers=HEADERS)
        state = {"history": self.history[key]} if self.history.get(key) else {}
        if run:
            if self.origin == "https://" + RC2_HOST:
                state["receipt"] = run.receipt
            state.update(id=run.id, client=run.client, attempt=run.attempt, elapsedMs=run.elapsed())
        return JSONResponse(state, headers=HEADERS)


def factory():
    host = os.environ.get("PUBLIC_HOST")
    if (os.getenv("DEV3_TRIAL") != "1"
            or host not in {"trial.henubci.test:36443", "127.0.0.1:35443", RC2_HOST}
            or any(os.getenv(k, "0") != "0" for k in ("MCP_GATEWAY_CHAT", "MCP_GATEWAY_DRAFTS",
                                                       "MCP_TASK_WRITES", "MCP_CHAT_CREATE"))
            or any(os.getenv(k) for k in ("MCP_OAUTH_STORE", "MCP_OAUTH_STORE_KEY",
                                          "MCP_REMOTE_CHAT_SECRET", "HENUBCI_PUBLIC_CLIENTS"))):
        raise ValueError("计时服务仅支持指定本机隔离环境、只读权限和临时授权")
    origin = "https://" + host
    if host == RC2_HOST and os.getenv("RC2_TRIAL_JOURNAL") == "1":
        # Refuse to mix two sessions or to run without the staging journal.
        JOURNAL.touch(mode=0o600, exist_ok=False)
    provider = TrialProvider(origin)
    site = claude.Site(origin, None)
    app = claude.create(host, provider=lambda _: provider)

    async def trial(scope, receive, send):
        if scope["type"] == "http":
            req = Request(scope, receive)
            if req.url.path.startswith("/__trial"):
                try:
                    response = await provider.page(req, site)
                except OSError:
                    response = Response(status_code=503, headers=HEADERS)
                return await response(scope, receive, send)
            if req.url.path == gateway.RESOURCE and req.method == "POST":
                return await provider.measure(req, receive, send, app)
        return await app(scope, receive, send)

    return gateway.with_healthz(trial)
