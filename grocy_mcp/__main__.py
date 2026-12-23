import os
import sys

from .client import GrocyClient
from .server import build_server


def main() -> None:
    url = os.environ.get("GROCY_URL")
    if not url:
        sys.exit("grocy-mcp: set GROCY_URL (e.g. http://127.0.0.1:9283) and GROCY_API_KEY")
    transport = os.environ.get("GROCY_MCP_TRANSPORT", "stdio")
    if transport not in ("stdio", "http"):
        sys.exit("grocy-mcp: GROCY_MCP_TRANSPORT must be 'stdio' or 'http'")
    client = GrocyClient(url, os.environ.get("GROCY_API_KEY"))
    if transport == "stdio":
        build_server(client).run("stdio")
        return

    import uvicorn

    from .http import build_app

    try:
        # No local file access for remote callers.
        app = build_app(build_server(client, local_files=False), os.environ.get("GROCY_MCP_TOKEN", ""))
    except ValueError as e:
        sys.exit(f"grocy-mcp: GROCY_MCP_TOKEN: {e}")
    uvicorn.run(app, host=os.environ.get("GROCY_MCP_HOST", "127.0.0.1"),
                port=int(os.environ.get("GROCY_MCP_PORT", "8000")))


if __name__ == "__main__":
    main()
