"""Pooled httpx backend client.

One pooled httpx.AsyncClient is created at server startup and shared by every
tool call. Never build a fresh client per invocation: that pattern leaks memory
when close() is skipped and wastes TLS handshakes when it isn't.

Credentials are per-request, so they travel as a header on each call rather
than being baked into the client at construction time.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from .auth import Credential
from .config import Settings

logger = logging.getLogger(__name__)

USER_AGENT = "kita-mcp-server/0.1.0"


class BackendError(Exception):
    """A backend call failed in a way the caller should see."""

    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class BackendClient:
    def __init__(self, settings: Settings):
        self._settings = settings
        self._client = httpx.AsyncClient(
            base_url=settings.api_base_url,
            timeout=settings.api_timeout,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def get(
        self,
        path: str,
        credential: Credential,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """GET `path` on the backend and return the decoded JSON body."""
        clean_params = {k: v for k, v in (params or {}).items() if v is not None}

        try:
            response = await self._client.get(
                path,
                params=clean_params,
                headers={"Authorization": credential.auth_header()},
            )
        except httpx.TimeoutException as exc:
            raise BackendError(
                f"Backend API timed out after {self._settings.api_timeout}s"
            ) from exc
        except httpx.HTTPError as exc:
            raise BackendError(f"Could not reach the backend API: {exc}") from exc

        if response.is_success:
            try:
                return response.json()
            except ValueError as exc:
                raise BackendError("Backend returned a non-JSON response") from exc

        raise translate_error(response)


def translate_error(response: httpx.Response) -> BackendError:
    """Convert a failed backend response into the error an agent will read.

    Decide your policy explicitly:
      * Pass 4xx bodies through (the caller caused it; detail helps them
        self-correct) and replace 5xx bodies with a generic message + request id.
      * Truncate aggressively — long bodies burn the agent's context.
    """
    detail = response.text.strip()
    if len(detail) > 500:
        detail = detail[:500] + "..."
    logger.warning("Backend %s on %s: %s", response.status_code, response.url.path, detail)
    return BackendError(
        f"Backend API returned {response.status_code}: {detail or 'no detail'}",
        status_code=response.status_code,
    )
