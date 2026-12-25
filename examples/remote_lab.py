"""In-process OAuth test issuer and read-only Streamable HTTP resource.

Synthetic identities only. No listener, disk credentials, production APIs or stdio bridge.
"""

from base64 import urlsafe_b64encode
from dataclasses import dataclass
from hashlib import sha256
import re
import secrets
from time import time
from urllib.parse import urlencode

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import AnyHttpUrl
from starlette.applications import Starlette
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Route

ISSUER = "https://issuer.invalid"
BASE = "https://127.0.0.1:49709"
RESOURCE = BASE + "/mcp"
CLIENT = "local-fixture"
CALLBACK = "https://client.invalid/callback"
SCOPE = "tasks:read"
TASKS = {"demo-a": ["模拟任务甲"], "demo-b": ["模拟任务乙"]}


@dataclass(frozen=True)
class Grant:
    subject: str
    challenge: str
    expires: float


class Laboratory:
    def __init__(self):
        self.codes: dict[str, Grant] = {}
        self.tokens: dict[str, AccessToken] = {}
        self.enabled = set(TASKS)

    def issuer(self, *, subject: str, consent: bool):
        """Inject the fixture's identity and consent outside the HTTP request."""

        async def metadata(request):
            return JSONResponse(
                dict(
                    issuer=ISSUER,
                    authorization_endpoint=ISSUER + "/authorize",
                    token_endpoint=ISSUER + "/token",
                    revocation_endpoint=ISSUER + "/revoke",
                    token_endpoint_auth_methods_supported=["none"],
                    response_types_supported=["code"],
                    grant_types_supported=["authorization_code"],
                    code_challenge_methods_supported=["S256"],
                    scopes_supported=[SCOPE],
                )
            )

        def error(reason):
            return JSONResponse({"error": reason}, status_code=400)

        async def authorize(request):
            q = request.query_params
            if (
                len(q) != len(q.multi_items())
                or q.get("client_id") != CLIENT
                or q.get("redirect_uri") != CALLBACK
                or q.get("resource") != RESOURCE
                or q.get("response_type") != "code"
                or not q.get("state")
                or q.get("scope") != SCOPE
                or q.get("code_challenge_method") != "S256"
                or not re.fullmatch(r"[A-Za-z0-9_-]{43}", q.get("code_challenge", ""))
            ):
                return error("invalid_request")
            if not consent or subject not in self.enabled:
                return error("access_denied")
            code = secrets.token_urlsafe(32)
            self.codes[code] = Grant(subject, q["code_challenge"], time() + 60)
            return RedirectResponse(
                CALLBACK
                + "?"
                + urlencode(dict(code=code, state=q["state"], iss=ISSUER)),
                status_code=302,
                headers={"Cache-Control": "no-store"},
            )

        async def token(request):
            data = await request.form()
            if (
                len(data) != len(data.multi_items())
                or data.get("client_id") != CLIENT
                or data.get("redirect_uri") != CALLBACK
                or data.get("resource") != RESOURCE
                or data.get("grant_type") != "authorization_code"
            ):
                return error("invalid_request")
            grant = self.codes.pop(data.get("code"), None)
            verifier = data.get("code_verifier", "")
            if (
                not grant
                or grant.expires <= time()
                or grant.subject not in self.enabled
                or not re.fullmatch(r"[a-zA-Z0-9._~-]{43,128}", verifier)
            ):
                return error("invalid_grant")
            challenge = (
                urlsafe_b64encode(sha256(verifier.encode("ascii")).digest())
                .decode()
                .rstrip("=")
            )
            if not secrets.compare_digest(challenge, grant.challenge):
                return error("invalid_grant")
            key = secrets.token_urlsafe(32)
            self.tokens[key] = AccessToken(
                token=key,
                subject=grant.subject,
                scopes=[SCOPE],
                resource=RESOURCE,
                expires_at=int(time()) + 600,
                client_id=CLIENT,
                claims={"iss": ISSUER},
            )
            return JSONResponse(
                dict(
                    access_token=key, expires_in=600, token_type="Bearer", scope=SCOPE
                ),
                headers={"Cache-Control": "no-store"},
            )

        async def revoke(request):
            data = await request.form()
            if data.get("client_id") != CLIENT:
                return error("invalid_client")
            self.tokens.pop(data.get("token"), None)
            return JSONResponse({})

        return Starlette(
            routes=[
                Route("/.well-known/oauth-authorization-server", metadata),
                Route("/authorize", authorize),
                Route("/token", token, methods=["POST"]),
                Route("/revoke", revoke, methods=["POST"]),
            ]
        )

    async def verify_token(self, token: str) -> AccessToken | None:
        item = self.tokens.get(token)
        if (
            item
            and item.resource == RESOURCE
            and item.client_id == CLIENT
            and item.subject in self.enabled
            and (item.claims or {}).get("iss") == ISSUER
            and (item.expires_at or 0) > time()
        ):
            return item
        return None

    def resource(self):
        server = FastMCP(
            "HenuBCI local lab",
            host="127.0.0.1",
            stateless_http=True,
            json_response=True,
            token_verifier=self,
            auth=AuthSettings(
                issuer_url=AnyHttpUrl(ISSUER),
                required_scopes=[SCOPE],
                resource_server_url=AnyHttpUrl(RESOURCE),
                validate_token_resource=True,
            ),
        )

        @server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True))
        async def list_my_tasks() -> dict[str, object]:
            """仅查询授权成员本人的模拟任务。"""
            auth = get_access_token()
            if not auth or auth.subject not in self.enabled or SCOPE not in auth.scopes:
                raise ValueError("无权访问")
            return {"source": "本地模拟", "tasks": TASKS[auth.subject]}

        return server.streamable_http_app()
