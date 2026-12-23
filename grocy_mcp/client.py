"""Thin async client for the Grocy REST API."""

from typing import Any
from urllib.parse import quote

import httpx
from mcp.server.mcpserver.exceptions import ToolError


class GrocyClient:
    def __init__(self, url: str, api_key: str | None = None):
        self.base = url.rstrip("/") + "/api"
        headers = {"GROCY-API-KEY": api_key} if api_key else {}
        # No redirect following: the API key must only ever go to the configured host.
        self.http = httpx.AsyncClient(headers=headers, timeout=30, follow_redirects=False)

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Any = None,
        json: Any = None,
        content: bytes | None = None,
    ) -> Any:
        if not path.startswith("/") or ".." in path or "?" in path or "#" in path:
            raise ToolError("path must start with '/' and contain no '..', '?' or '#' (use query)")
        headers = {"Content-Type": "application/octet-stream"} if content is not None else None
        try:
            r = await self.http.request(
                method, self.base + path, params=params, json=json, content=content, headers=headers
            )
        except httpx.HTTPError as e:
            raise ToolError(f"Could not reach Grocy: {e!r}") from e

        if r.status_code >= 300:
            try:
                message = r.json()["error_message"]
            except (ValueError, KeyError, TypeError):
                message = r.text[:300]
            raise ToolError(f"Grocy returned HTTP {r.status_code}: {message}")
        if not r.content:
            return {"ok": True}
        try:
            return r.json()
        except ValueError:
            kind = r.headers.get("content-type", "")
            if kind.startswith("text/"):
                return {"content_type": kind, "text": r.text[:20000]}
            return {"content_type": kind, "bytes": len(r.content)}

    async def get(self, path: str, **params: Any) -> Any:
        return await self.request("GET", path, params={k: v for k, v in params.items() if v is not None})

    async def post(self, path: str, body: dict | None = None) -> Any:
        return await self.request("POST", path, json=clean(body or {}))

    async def objects(self, entity: str, *filters: str, **params: Any) -> list[dict]:
        query = [("query[]", f) for f in filters]
        query += [(k, v) for k, v in params.items() if v is not None]
        return await self.request("GET", f"/objects/{quote(entity, safe='')}", params=query)


def clean(body: dict) -> dict:
    """Drop unset values so Grocy applies its own defaults."""
    return {k: v for k, v in body.items() if v is not None}
