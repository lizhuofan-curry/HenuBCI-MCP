"""HTTP boundary for OAuth discovery, browser forms and token requests."""
import asyncio
from contextlib import suppress

import httpx
from starlette.responses import JSONResponse, Response

from .app import HEADERS
from .claude_auth import AUTH, PRM, SCOPE, error


def stop(status, **headers):
    return Response(status_code=status, headers={**HEADERS, **headers})


class OAuthRoutes:
    def __init__(self, auth, site):
        self.auth = auth
        self.site = site
        self.prefix = getattr(auth, "prefix", AUTH)
        self.store = getattr(auth, "store", None)
        scopes = getattr(auth, "scopes", SCOPE)
        self.resource = auth.resource[len(auth.origin):]
        self.challenge_header = f'Bearer resource_metadata="{auth.origin}{PRM}{self.resource}", scope="{scopes}"'

    def challenge(self):
        return stop(401, **{"WWW-Authenticate": self.challenge_header})

    async def cleanup(self):
        while True:
            await asyncio.sleep(60)
            self.auth.cleanup()
            if self.store:
                with suppress(ValueError):
                    self.store.save(self.auth)

    def signed_out(self, grant):
        key = self.auth.grant_key(grant.member, grant.client)
        if self.auth.grants.get(key) is grant:
            del self.auth.grants[key]
            if self.store:
                try:
                    self.store.save(self.auth)
                except ValueError:
                    return stop(503)
        return self.challenge()

    def discovery(self, req):
        self.auth.cleanup()
        path = req.url.path
        meta = self.auth.metadata(path)
        if meta and req.method in ("GET", "HEAD"):
            return JSONResponse(meta, headers=HEADERS)
        if req.method == "GET" and path == self.prefix + "/authorize":
            return self.auth.start(req)
        return None

    async def handle(self, req):
        path = req.url.path
        if path == self.prefix + "/register" and req.method == "POST" and hasattr(self.auth, "register"):
            return await self.auth.register(req)
        browser = path in (self.prefix + "/manage", self.prefix + "/consent")
        if not browser and path not in (self.prefix + "/token", self.prefix + "/revoke"):
            return stop(404)
        if "authorization" in req.headers:
            return stop(403)
        form = None
        if req.method == "POST":
            if browser and req.headers.getlist("origin") != [self.auth.origin]:
                return stop(403)
            if req.headers.get("content-type", "").split(";")[0].strip() != "application/x-www-form-urlencoded":
                return stop(415)
            if len(await req.body()) > 8192:
                return stop(413)
            form = await req.form()
            if len(form.multi_items()) != len(form):
                return stop(400)
        elif not browser or req.method != "GET":
            return stop(405)
        try:
            async with asyncio.timeout(12):
                if browser:
                    result = await self.auth.browser(req, self.site, form)
                elif path == self.prefix + "/token":
                    result = await self.auth.token(req, form, self.site.active)
                else:
                    result = self.auth.revoke(form)
        except (ValueError, KeyError, TypeError, httpx.HTTPError, TimeoutError):
            result = error("temporarily_unavailable", 503)
        finally:
            if self.store:
                try:
                    self.store.save(self.auth)
                except ValueError:
                    result = error("temporarily_unavailable", 503)
        return result
