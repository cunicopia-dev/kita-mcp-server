"""kita-mcp-server: a generic FastMCP resource server over any REST backend.

Part of the kita fleet (Keith's Information Technology Architecture) — the
micro-SaaS framework. Stateless by design: no state behind the session id,
so any replica can serve any request.

Runtime contract baked into config defaults:
    host 0.0.0.0 | port 8000 | POST /mcp | stateless HTTP

Inbound authentication is the platform's job (your gateway / runtime validates
credentials before the request reaches this process). This server is a pure
resource server: it reads the already-verified credential off the request and
forwards it to the backend (see app/auth.py).

Patterns baked in:
- FastMCP `instructions` kept to two sentences: it is prepended to every
  session, so length is paid out of the tools' context budget.
- Tool annotations: {"readOnlyHint": True, "destructiveHint": False}.
- _get(): resolve credential -> pooled backend call.
- _prune(): strip internal bookkeeping fields from backend payloads before
  handing them to the agent.
- Lifespan: create the pooled client once, close it once.
- A real tool docstring is a contract with the LLM — it carries usage
  examples and tells the agent what NOT to conclude.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastmcp import FastMCP
from pydantic import Field

from .auth import MissingCredential, resolve
from .client import BackendClient
from .config import Settings, load_settings

SETTINGS: Settings = load_settings()

logging.basicConfig(
    level=getattr(logging, SETTINGS.log_level, logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("kita.mcp")

_backend_client: BackendClient | None = None


def backend() -> BackendClient:
    """The shared, pooled backend client."""
    global _backend_client
    if _backend_client is None:
        _backend_client = BackendClient(SETTINGS)
    return _backend_client


@asynccontextmanager
async def lifespan(_server: FastMCP):
    backend()
    logger.info("Backend %s, MCP on %s:%s%s",
                SETTINGS.api_base_url, SETTINGS.host, SETTINGS.port, SETTINGS.path)
    try:
        yield
    finally:
        if _backend_client is not None:
            await _backend_client.aclose()


mcp = FastMCP(
    "kita-mcp-server",
    version="0.1.0",
    # Read once per session. Put domain orientation + guardrails here, two
    # sentences max. Replace with your own domain copy.
    instructions=(
        "Data access over a REST backend. Start with hello() to check "
        "connectivity, then use the domain tools below.\n\n"
        "Every tool is read-only — the server cannot write or mutate state."
    ),
    lifespan=lifespan,
)

READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True}


async def _get(path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Resolve the caller's credential and issue a backend GET."""
    try:
        credential = resolve(SETTINGS.api_key)
    except MissingCredential as exc:
        raise ValueError(str(exc)) from exc
    return await backend().get(path, credential, params)


def _prune(payload: dict[str, Any], *paths: tuple[str, ...]) -> dict[str, Any]:
    """Drop internal bookkeeping the caller has no use for, in place.

    Each path is a sequence of keys ending in the field to remove; a `[]`
    segment maps over a list. Strip raw scores, fetch timestamps, anything
    that is debug payload rather than answer.
    """
    for path in paths:
        nodes: list[Any] = [payload]
        for segment in path[:-1]:
            following: list[Any] = []
            for node in nodes:
                if segment == "[]":
                    following.extend(x for x in node if isinstance(x, dict))
                elif isinstance(node, dict) and isinstance(child := node.get(segment), (dict, list)):
                    following.append(child)
            nodes = following
        for node in nodes:
            if isinstance(node, dict):
                node.pop(path[-1], None)
    return payload


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

@mcp.tool(annotations={"title": "Hello", **READ_ONLY})
async def hello(name: Annotated[str, Field(description="Who to greet")] = "world") -> dict[str, Any]:
    """Hello-world connectivity check. Takes no backend dependency.

    Example:
        hello("agent")
    """
    return {"greeting": f"Hello, {name}!", "transport": "streamable-http"}


@mcp.tool(annotations={"title": "Status", **READ_ONLY})
async def status() -> dict[str, Any]:
    """Backend health via the /v1/status endpoint, minus internal bookkeeping.

    Assumes your backend exposes a conventional /v1/status health endpoint;
    adjust the path to match your API.

    Example:
        status()
    """
    payload = await _get("/v1/status")
    return _prune(payload, ("debug",), ("meta", "fetch_timestamps"))


def main() -> None:
    mcp.run(
        transport="http",
        host=SETTINGS.host,
        port=SETTINGS.port,
        path=SETTINGS.path,
        stateless_http=True,
        show_banner=False,
    )


if __name__ == "__main__":
    main()
