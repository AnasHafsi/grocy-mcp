import pytest
from starlette.testclient import TestClient

from grocy_mcp.client import GrocyClient
from grocy_mcp.http import build_app
from grocy_mcp.server import build_server

TOKEN = "t" * 40
INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "test", "version": "0"}}}
HEADERS = {"Accept": "application/json, text/event-stream", "Host": "mcp.example.org"}


def app(token=TOKEN):
    return build_app(build_server(GrocyClient("http://grocy.invalid"), local_files=False), token)


def test_requires_the_token():
    with TestClient(app()) as client:
        for auth in (None, "Bearer wrong", TOKEN):
            headers = HEADERS | ({"Authorization": auth} if auth else {})
            assert client.post("/mcp", json=INIT, headers=headers).status_code == 401
        ok = client.post("/mcp", json=INIT, headers=HEADERS | {"Authorization": f"Bearer {TOKEN}"})
        assert ok.status_code == 200 and ok.json()["result"]["serverInfo"]["name"] == "grocy"

        listing = client.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                              headers=HEADERS | {"Authorization": f"Bearer {TOKEN}"})
        names = {t["name"] for t in listing.json()["result"]["tools"]}
        assert "get_stock" in names and "upload_file" not in names


def test_refuses_a_weak_token():
    for token in ("", "short"):
        with pytest.raises(ValueError):
            app(token)
