# grocy-mcp

MCP server for [grocy-extended](https://github.com/AnasHafsi/grocy-extended). It talks to Grocy's
REST API, so the app needs no changes. Tested against grocy-extended 1.1.0.
Transports: stdio (local) and HTTP with a bearer token (remote).

## Setup

```bash
git clone https://github.com/AnasHafsi/grocy-mcp.git
cd grocy-mcp
python3 -m venv .venv
.venv/bin/pip install -e .
```

In Grocy, create an API key (user menu → Manage API keys), then register the server:

```bash
claude mcp add grocy --scope user \
  --env GROCY_URL=http://127.0.0.1:9283 \
  --env GROCY_API_KEY=<your key> \
  -- "$PWD/.venv/bin/grocy-mcp"
```

The key acts as its user, with that user's permissions. A non-admin user limits what the
tools can do.

## Remote access (phone, claude.ai)

Run it as a container next to Grocy, behind a reverse proxy that provides HTTPS.
Make a token with `openssl rand -hex 32`.

```yaml
  grocy-mcp:
    image: ghcr.io/anashafsi/grocy-mcp:latest
    restart: unless-stopped
    environment:
      - GROCY_URL=http://grocy-extended
      - GROCY_API_KEY=${GROCY_API_KEY}
      - GROCY_MCP_TOKEN=${GROCY_MCP_TOKEN}
    networks:
      - proxy_network
```

CI publishes the image after the tests pass: `latest` follows `main`, and `v*` tags get a version
tag. To update, run `docker compose pull grocy-mcp && docker compose up -d grocy-mcp`.

Point the proxy at `grocy-mcp:8000`. In Claude, add a custom connector with the URL
`https://<your host>/mcp`, sign-in method "API key", sent as `Authorization: Bearer <token>`.

Anyone holding the token can do everything the Grocy API key allows, so use a non-admin
user's key if you don't need user management. `upload_file` is not offered over HTTP.

## Tools

- **Stock and products:** find, view, create, add, consume, open, transfer, correct, undo, expiring
- **Shopping list:** view, add, remove, fill, clear
- **Recipes:** list, view, create, consume, add missing items to the shopping list
- **Meal plan:** view, add, remove
- **Everything else:** `list_objects`, `create_object`, `update_object`, `delete_object`,
  `describe_api`, `api_get`, `api_write`, `upload_file`

Tools that change or delete data are marked destructive. Deleting cannot be undone.

## Tests

The tests write data. Use a throwaway demo instance, never your real one:

```bash
docker run -d --rm --name grocy-mcp-test -e GROCY_MODE=demo -p 127.0.0.1:9299:80 \
  ghcr.io/anashafsi/grocy-extended:1.1.0
curl -sL -o /dev/null http://127.0.0.1:9299/   # creates the database and demo data
.venv/bin/pip install -e '.[test]'
GROCY_TEST_URL=http://127.0.0.1:9299 .venv/bin/pytest
docker stop grocy-mcp-test
```
