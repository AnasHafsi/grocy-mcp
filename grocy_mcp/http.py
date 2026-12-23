"""Streamable HTTP transport behind a bearer token, for remote clients."""

import hmac

from mcp.server.mcpserver import MCPServer

MIN_TOKEN_LENGTH = 32


class BearerAuth:
    """ASGI middleware: rejects every HTTP request that lacks the token."""

    def __init__(self, app, token: str):
        if len(token) < MIN_TOKEN_LENGTH:
            raise ValueError(f"the token must be at least {MIN_TOKEN_LENGTH} characters")
        self.app = app
        self.expected = f"Bearer {token}".encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "lifespan":
            given = dict(scope.get("headers", [])).get(b"authorization", b"")
            if scope["type"] != "http" or not hmac.compare_digest(given, self.expected):
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"www-authenticate", b"Bearer")]})
                await send({"type": "http.response.body", "body": b"Unauthorized"})
                return
        await self.app(scope, receive, send)


def build_app(server: MCPServer, token: str) -> BearerAuth:
    # host="0.0.0.0" turns off the SDK's localhost-only Host check, which would reject
    # requests arriving through a reverse proxy. The token is what protects the endpoint.
    return BearerAuth(server.streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0"), token)
