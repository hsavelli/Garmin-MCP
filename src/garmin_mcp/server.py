"""FastMCP server assembly."""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from . import __version__, prompts, resources, tools

INSTRUCTIONS = """\
Garmin Connect health and fitness data.

Authentication happens server-side from stored OAuth tokens or environment
variables; never ask the user for Garmin credentials. If a call reports that
authentication is not configured, relay its setup instructions to the user.

Conventions:
- Dates are YYYY-MM-DD; most date parameters also accept 'today' and
  'yesterday' and default to today.
- Tools return curated summaries sized for model context. For complete
  raw payloads use the garmin://... resources (e.g. garmin://sleep/{date})
  or the include_raw parameter where available.
- Range tools accept at most 31 days per call; chunk longer analyses.
"""


def create_server(host: str = "127.0.0.1", port: int = 8000) -> FastMCP:
    mcp = FastMCP(
        "garmin-mcp",
        instructions=INSTRUCTIONS,
        website_url="https://github.com/hsavelli/Garmin-MCP",
        host=host,
        port=port,
    )
    tools.register_all(mcp)
    resources.register(mcp)
    prompts.register(mcp)
    return mcp


__all__ = ["create_server", "INSTRUCTIONS", "__version__"]
