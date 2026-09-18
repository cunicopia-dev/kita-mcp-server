# Pin the platform to match your runtime. AWS Bedrock AgentCore requires
# linux/arm64; pinning it in FROM means an accidental `docker build` on an
# x86 machine fails loudly here instead of producing an image the runtime
# silently refuses to start. If you deploy elsewhere, adjust to match.
FROM --platform=linux/arm64 python:3.12-slim AS builder

WORKDIR /build
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM --platform=linux/arm64 python:3.12-slim

COPY --from=builder /install /usr/local

WORKDIR /srv
COPY app/ ./app/

RUN useradd --create-home --uid 1000 mcp
USER mcp

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    KITA_MCP_HOST=0.0.0.0 \
    KITA_MCP_PORT=8000 \
    KITA_MCP_PATH=/mcp

# The standard MCP-over-HTTP contract: 0.0.0.0:8000, POST /mcp.
EXPOSE 8000

# No HEALTHCHECK: /mcp is POST-only and most runtimes probe the platform
# itself, so a container-level GET healthcheck would only ever report a
# false failure. Add one if your backend exposes a GET-able health path.

CMD ["python", "-m", "app.server"]
