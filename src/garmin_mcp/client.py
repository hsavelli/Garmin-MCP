"""Shared Garmin client access for tools and resources.

The garminconnect library is synchronous; every call runs in a worker thread
so the MCP event loop is never blocked. Garmin errors are translated into
messages the model can act on.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from garminconnect import (
    Garmin,
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)
from mcp.server.fastmcp.exceptions import ToolError

from . import auth

logger = logging.getLogger(__name__)

_client: Garmin | None = None
_login_lock = asyncio.Lock()


def set_client(client: Garmin | None) -> None:
    """Inject a client (used by tests and the login CLI)."""
    global _client
    _client = client


async def get_client() -> Garmin:
    """Return the authenticated client, logging in lazily on first use."""
    global _client
    if _client is None:
        async with _login_lock:
            if _client is None:
                _client = await asyncio.to_thread(auth.create_client)
    return _client


async def call(method: str, /, *args: Any, **kwargs: Any) -> Any:
    """Invoke a garminconnect method in a worker thread with error mapping."""
    client = await get_client()
    func = getattr(client, method)
    try:
        return await asyncio.to_thread(func, *args, **kwargs)
    except GarminConnectTooManyRequestsError as exc:
        raise ToolError(
            "Garmin Connect rate limit reached. Wait a few minutes before "
            "retrying, and prefer smaller date ranges."
        ) from exc
    except GarminConnectAuthenticationError as exc:
        set_client(None)  # force a fresh login on the next call
        raise ToolError(
            f"Garmin Connect session expired or was rejected: {exc}. "
            "The server will re-authenticate on the next request; if this "
            "persists, re-run `garmin-mcp login`."
        ) from exc
    except GarminConnectConnectionError as exc:
        raise ToolError(f"Could not reach Garmin Connect: {exc}") from exc
    except ValueError as exc:
        # garminconnect validates inputs (dates, ids, units) with ValueError
        raise ToolError(str(exc)) from exc
