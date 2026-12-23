import os
import sys

from .client import GrocyClient
from .server import build_server


def main() -> None:
    url = os.environ.get("GROCY_URL")
    if not url:
        sys.exit("grocy-mcp: set GROCY_URL (e.g. http://127.0.0.1:9283) and GROCY_API_KEY")
    build_server(GrocyClient(url, os.environ.get("GROCY_API_KEY"))).run("stdio")


if __name__ == "__main__":
    main()
