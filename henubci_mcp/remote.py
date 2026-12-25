"""Opt-in OAuth resource. Never imports a local login or starts a listener on import."""

from dataclasses import dataclass, field
import json
import os
from time import time
from urllib.parse import urlsplit

import httpx
from pydantic import AnyHttpUrl
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

SCOPE = "mcp:identity"


@dataclass(frozen=True)
class Resource:
    issuer: str
    endpoint: str
    resource: str
    client: str
    secret: str = field(repr=False)
    allowed_client: str
    members: dict[str, int] = field(repr=False)
    transport: httpx.AsyncBaseTransport | None = field(default=None, repr=False)

    def __post_init__(self):
        # Exact, administrator-pinned HTTPS endpoints. Never discover a URL from a token.
        for url in (self.issuer, self.endpoint, self.resource):
            parts = urlsplit(url)
            if (
                parts.scheme != "https"
                or not parts.hostname
                or parts.username is not None
                or parts.query
                or parts.fragment
                or str(AnyHttpUrl(url)).rstrip("/") != url.rstrip("/")
            ):
                raise ValueError("需要固定 HTTPS 地址，不得带查询参数或用户信息")
        if (
            urlsplit(self.resource).path != "/mcp"
            or not all(
                x.strip() for x in (self.client, self.secret, self.allowed_client)
            )
            or ":" in self.client
        ):
            raise ValueError("请配置客户端和 /mcp 资源")
        if (
            not isinstance(self.members, dict)
            or not self.members
            or not all(
                isinstance(k, str) and k.strip() and type(v) is int and v > 0
                for k, v in self.members.items()
            )
        ):
            raise ValueError("需要显式主体绑定")

    async def verify_token(self, token: str) -> AccessToken | None:
        if not token or len(token) > 8192:
            return None
        try:
            async with httpx.AsyncClient(
                transport=self.transport,
                timeout=5,
                trust_env=False,
                follow_redirects=False,
            ) as client:
                response = await client.post(
                    self.endpoint,
                    auth=(self.client, self.secret),
                    data={"token": token, "token_type_hint": "access_token"},
                    headers={"Accept": "application/json"},
                )
            if response.status_code != 200 or len(response.content) > 65536:
                return None
            data = response.json()
        except (ValueError, httpx.HTTPError, RecursionError):
            return None
        now = time()
        if not isinstance(data, dict) or (
            data.get("active") is not True
            or data.get("iss") != self.issuer
            or data.get("aud") not in (self.resource, [self.resource])
            or data.get("client_id") != self.allowed_client
            or not isinstance(data.get("sub"), str)
            or data["sub"] not in self.members
            or type(data.get("exp")) is not int
            or data["exp"] <= now
            or type(data.get("nbf", 0)) is not int
            or data.get("nbf", 0) > now
            or not isinstance(data.get("token_type"), str)
            or data["token_type"].lower() != "bearer"
            or "cnf" in data
            or data.get("token_use", "access") != "access"
            or not isinstance(data.get("scope", ""), str)
        ):
            return None
        return AccessToken(
            token=token,
            client_id=self.allowed_client,
            subject=data["sub"],
            resource=self.resource,
            expires_at=data["exp"],
            scopes=data.get("scope", "").split(" "),
        )

    def app(self):
        authority = urlsplit(self.resource).netloc
        server = FastMCP(
            "HenuBCI remote identity",
            host="127.0.0.1",
            stateless_http=True,
            json_response=True,
            token_verifier=self,
            transport_security=TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=[authority],
                allowed_origins=["https://" + authority],
            ),
            auth=AuthSettings(
                issuer_url=AnyHttpUrl(self.issuer),
                required_scopes=[SCOPE],
                resource_server_url=AnyHttpUrl(self.resource),
                validate_token_resource=True,
            ),
        )

        @server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True))
        async def get_remote_identity() -> dict[str, int]:
            """查看此授权主体绑定的成员编号。"""
            auth = get_access_token()
            if (
                not auth
                or not auth.subject
                or auth.subject not in self.members
                or SCOPE not in auth.scopes
            ):
                raise ValueError("身份未绑定")
            return {"memberId": self.members[auth.subject]}

        return server.streamable_http_app()


def remote_app():
    """ASGI factory. Missing configuration fails at startup."""

    def setting(key):
        return os.environ["HENUBCI_OAUTH_" + key]

    return Resource(
        setting("ISSUER"),
        setting("INTROSPECTION_URL"),
        setting("RESOURCE"),
        setting("CLIENT_ID"),
        setting("CLIENT_SECRET"),
        setting("ALLOWED_CLIENT"),
        json.loads(setting("MEMBERS")),
    ).app()
