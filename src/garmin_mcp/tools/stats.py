"""Daily statistics tools."""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from ..client import call
from ..models import DailyStats
from . import READ_ONLY, date_range_arg, parse_date_arg


async def get_daily_stats(date: str | None = None) -> DailyStats:
    """Get curated daily wellness stats (steps, calories, heart rate, stress,
    body battery, intensity minutes, sleep) for a date. Defaults to today.
    """
    day = parse_date_arg(date)
    raw = await call("get_stats", day.isoformat()) or {}
    return DailyStats.from_garmin(raw, day.isoformat())


async def get_stats_range(start_date: str, end_date: str) -> list[DailyStats]:
    """Get curated daily stats for each day in a range (inclusive).

    Maximum 31 days per request; chunk longer ranges.
    """
    days = date_range_arg(start_date, end_date)
    results: list[DailyStats] = []
    for day in days:
        raw = await call("get_stats", day.isoformat())
        if raw:
            results.append(DailyStats.from_garmin(raw, day.isoformat()))
    return results


async def get_steps_data(date: str | None = None) -> Any:
    """Get intraday step counts in 15-minute buckets for a date (defaults to
    today), including activity level per bucket."""
    day = parse_date_arg(date)
    return await call("get_steps_data", day.isoformat())


def register(mcp: FastMCP) -> None:
    mcp.tool(annotations=READ_ONLY, title="Get daily stats")(get_daily_stats)
    mcp.tool(annotations=READ_ONLY, title="Get stats for date range")(get_stats_range)
    mcp.tool(annotations=READ_ONLY, title="Get intraday steps")(get_steps_data)
