"""Tool registration and helpers shared across tool modules."""

from __future__ import annotations

from datetime import date

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations

from ..dates import date_range, parse_date

# Annotation presets. Clients use these to decide how much confirmation UX a
# tool call needs; without readOnlyHint every read prompts like a mutation.
READ_ONLY = ToolAnnotations(readOnlyHint=True)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False)


def parse_date_arg(value: str | None, param: str = "date") -> date:
    """parse_date with tool-friendly error reporting."""
    try:
        return parse_date(value, param)
    except ValueError as exc:
        raise ToolError(str(exc)) from None


def date_range_arg(start_date: str, end_date: str) -> list[date]:
    """date_range with tool-friendly error reporting."""
    try:
        return date_range(start_date, end_date)
    except ValueError as exc:
        raise ToolError(str(exc)) from None


def pick(raw: dict, keys: tuple[str, ...]) -> dict:
    """Project a Garmin payload onto an allowlist of keys."""
    return {key: raw[key] for key in keys if key in raw}


def register_all(mcp: FastMCP) -> None:
    from . import activities, devices, fitness, health, stats

    for module in (activities, stats, health, fitness, devices):
        module.register(mcp)
