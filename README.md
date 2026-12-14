# kita-mcp-server

A generic [FastMCP](https://github.com/jlowin/fastmcp) resource server over any
REST backend, served on streamable HTTP. Part of the
[kita](https://github.com/cunicopia-dev/kita) fleet — Keith's Information
Technology Architecture, the micro-SaaS framework.

Give it a backend base URL and it gives agents tools: per-request credential
forwarding, one pooled HTTP client, response pruning before payloads reach
the agent's context. Stateless by design — no state behind the session id,
so any replica can serve any request.

## Layout

```
app/
  server.py    FastMCP app: tools, _get/_prune helpers, lifespan, hello + status
  auth.py      Per-request credential resolution (X-API-Key > Bearer > env)
  client.py    One pooled httpx.AsyncClient for the whole process lifetime
  config.py    KITA_*-prefixed env Settings
Dockerfile     python:3.12-slim, platform-pinned, non-root user, /mcp POST contract
requirements.txt   fastmcp==3.4.5, httpx==0.28.1 (pinned — see comment)
.env.example   Placeholder config (shapes only, never secrets)
```

## Spin-up

```bash
cp .env.example .env   # fill in KITA_API_BASE_URL and KITA_API_KEY
pip install -r requirements.txt
python -m app.server
# POST {"jsonrpc":"2.0",...} to http://localhost:8000/mcp
```

Docker:

```bash
docker build -t kita-mcp-server .
docker run -p 8000:8000 \
  -e KITA_API_BASE_URL=https://api.example.com \
  -e KITA_API_KEY=your-key \
  kita-mcp-server
```

Verify with the bundled tools: `hello()` needs no backend; `status()` proxies
your backend's `/v1/status` health endpoint.

## Environment

| Variable           | Default                 | Purpose                                              |
|--------------------|-------------------------|------------------------------------------------------|
| `KITA_API_BASE_URL`| `https://api.example.com` | Backend this server proxies                        |
| `KITA_API_KEY`     | _(empty)_                | Server-wide fallback key (single-tenant / local dev) |
| `KITA_API_TIMEOUT` | `30`                    | Backend request timeout, seconds                     |
| `KITA_MCP_HOST`    | `0.0.0.0`               | Bind host                                            |
| `KITA_MCP_PORT`    | `8000`                  | Bind port                                            |
| `KITA_MCP_PATH`    | `/mcp`                  | POST path (streamable HTTP endpoint)                 |
| `KITA_LOG_LEVEL`   | `INFO`                  | Python log level                                     |

Auth precedence per request: `X-API-Key` header → `Authorization: Bearer`
header → `KITA_API_KEY` env var. Credentials travel in headers only — never
in query parameters (they end up in access logs).

## Add a tool

```python
@mcp.tool(annotations={"title": "Widgets", **READ_ONLY})
async def widgets(limit: Annotated[int, Field(ge=1, le=100)] = 10):
    """What the tool returns and how to use it. Examples help the agent.

    Example:
        widgets(5)
    """
    return _prune(await _get("/v1/widgets", {"limit": limit}), ("internal_score",))
```

Two shapes cover almost everything: `hello` (no backend dependency) and
`status` (proxy + prune). Copy one.

## Design rules baked in

- **Stateless.** No state behind the session id; any replica serves any request.
- **Inbound auth is the platform's job.** This process only forwards the
  credential — it validates nothing itself. Your gateway does that upstream.
- **One pooled client, closed once** at lifespan shutdown. A fresh client per
  invocation leaks memory when `close()` is skipped and wastes TLS
  handshakes when it isn't.
- **Tools are thin.** The backend does the work; the server prunes debug
  payload before the agent sees it (`_prune` drops bookkeeping fields by key
  path, with `[]` mapping over lists).
- **`instructions` stay short.** Prepended to every session; length is paid
  out of the tools' context budget. Two sentences, then stop.
- **A tool docstring is a contract with the LLM.** Usage examples plus what
  the agent should NOT conclude.
- **Errors are agent-readable.** 4xx bodies pass through (caller caused it,
  detail helps self-correction); bodies truncate at 500 chars so failures
  don't burn context.

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
If you build on kita-mcp-server, keep the NOTICE with your copy.

kita-mcp-server is part of [kita](https://github.com/cunicopia-dev/kita), a kit of small parts for building micro-SaaS.
