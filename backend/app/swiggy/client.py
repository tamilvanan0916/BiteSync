"""Read-only Swiggy Food MCP streamable-HTTP client wrapper.

Lazily imports the official `mcp` SDK so backend startup and lightweight unit
tests remain fast. Refuses any tool outside ALLOWED_READ_ONLY_TOOLS, requires
explicit configuration and outside-repository OAuth token directory, enforces
strict timeouts, and never leaks tokens or raw error internals.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

from app.core.errors import ProviderBadResponseError, ProviderUnavailableError
from app.swiggy.allowlist import assert_tool_allowed


class ReadOnlySwiggyMCPClient:
    """Bounded read-only MCP client using an explicit outside-repo OAuth token dir."""

    def __init__(
        self,
        *,
        enabled: bool,
        server_url: str | None,
        token_dir: Path | None,
        timeout_seconds: float = 8.0,
    ) -> None:
        self._enabled = enabled
        self._server_url = server_url
        self._token_dir = token_dir
        self._timeout_seconds = timeout_seconds

    @property
    def is_configured(self) -> bool:
        return bool(self._enabled and self._server_url and self._token_dir)

    def configuration_status(self) -> dict[str, object]:
        """Return safe non-secret configuration diagnostics (never paths or tokens)."""
        has_token_file = False
        if self._token_dir is not None and self._token_dir.is_dir():
            token_candidate = self._token_dir / "access_token"
            has_token_file = token_candidate.is_file()
        return {
            "enabled": self._enabled,
            "server_url_configured": self._server_url is not None,
            "token_dir_configured": self._token_dir is not None,
            "oauth_token_present": has_token_file,
            "live_ready": bool(self.is_configured and has_token_file),
        }

    def _read_bearer_token(self) -> str:
        if self._token_dir is None:
            raise ProviderUnavailableError(
                "Swiggy MCP token directory is not configured."
            )
        token_path = self._token_dir / "access_token"
        if not token_path.is_file():
            raise ProviderUnavailableError(
                "Swiggy MCP OAuth token is not available on this backend."
            )
        try:
            token = token_path.read_text(encoding="utf-8").strip()
        except OSError:
            raise ProviderUnavailableError(
                "Swiggy MCP OAuth token could not be read."
            ) from None
        if not token:
            raise ProviderUnavailableError(
                "Swiggy MCP OAuth token file is empty."
            )
        return token

    async def call_read_only_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> Any:
        """Invoke an allowlisted read-only Swiggy MCP tool with a hard timeout."""
        # Hard backend boundary check BEFORE touching network or credentials.
        assert_tool_allowed(tool_name)

        if not self._enabled or not self._server_url:
            raise ProviderUnavailableError(
                "Backend Swiggy MCP integration is disabled or not configured."
            )
        bearer_token = self._read_bearer_token()

        try:
            return await asyncio.wait_for(
                self._invoke_streamable_http(tool_name, arguments, bearer_token),
                timeout=self._timeout_seconds,
            )
        except TimeoutError:
            raise ProviderUnavailableError(
                "Swiggy MCP provider timed out."
            ) from None
        except (ProviderUnavailableError, ProviderBadResponseError):
            raise
        except Exception:
            # Never leak internal exception details, bearer tokens, or headers.
            raise ProviderUnavailableError(
                "Swiggy MCP provider is currently unavailable."
            ) from None

    async def _invoke_streamable_http(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        bearer_token: str,
    ) -> Any:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client

        headers = {"Authorization": f"Bearer {bearer_token}"}
        async with streamablehttp_client(self._server_url, headers=headers) as (
            read_stream,
            write_stream,
            _get_session_id,
        ):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.call_tool(tool_name, arguments)

        if getattr(result, "isError", False):
            raise ProviderUnavailableError("Swiggy MCP tool returned an error status.")

        content = getattr(result, "content", None) or []
        for block in content:
            text_val = getattr(block, "text", None)
            if isinstance(text_val, str) and text_val.strip():
                try:
                    return json.loads(text_val)
                except ValueError:
                    raise ProviderBadResponseError(
                        "Swiggy MCP returned malformed JSON content."
                    ) from None
        structured = getattr(result, "structuredContent", None)
        if structured is not None:
            return structured
        raise ProviderBadResponseError("Swiggy MCP returned an empty tool response.")
