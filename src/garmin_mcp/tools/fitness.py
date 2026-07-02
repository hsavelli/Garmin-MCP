"""Training, goals, badges, and workout tools."""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import call
from . import READ_ONLY, parse_date_arg, pick

_BADGE_KEYS = ("badgeId", "badgeKey", "badgeName", "badgeEarnedDate", "badgePoints")
_WORKOUT_KEYS = (
    "workoutId",
    "workoutName",
    "description",
    "estimatedDurationInSecs",
    "updateDate",
)


async def get_training_status(date: str | None = None) -> Any:
    """Get training status (productive/maintaining/etc.), load, and recovery
    information for a date. Defaults to today."""
    day = parse_date_arg(date)
    return await call("get_training_status", day.isoformat())


async def get_training_readiness(date: str | None = None) -> Any:
    """Get the training readiness score and its contributing factors (sleep,
    recovery time, HRV, load) for a date. Defaults to today."""
    day = parse_date_arg(date)
    return await call("get_training_readiness", day.isoformat())


async def get_max_metrics(date: str | None = None) -> Any:
    """Get VO2 max, fitness age, and heat/altitude acclimation for a date.
    Defaults to today."""
    day = parse_date_arg(date)
    return await call("get_max_metrics", day.isoformat())


async def get_race_predictions() -> Any:
    """Get current predicted race times for 5K, 10K, half marathon, and
    marathon."""
    return await call("get_race_predictions")


async def get_personal_records() -> Any:
    """Get personal records (fastest times, longest distances, etc.)."""
    return await call("get_personal_record")


async def get_goals(status: Literal["active", "future", "past"] = "active") -> Any:
    """Get goals by status."""
    return await call("get_goals", status)


async def get_earned_badges() -> list[dict[str, Any]]:
    """Get earned badges as compact summaries (name, date, points)."""
    raw = await call("get_earned_badges") or []
    return [pick(badge, _BADGE_KEYS) for badge in raw]


async def get_workouts(limit: int = 10) -> list[dict[str, Any]]:
    """List saved workouts as compact summaries (id, name, sport, duration)."""
    limit = max(1, min(int(limit), 100))
    raw = await call("get_workouts", 0, limit) or []
    workouts = []
    for item in raw:
        workout = pick(item, _WORKOUT_KEYS)
        workout["sport"] = (item.get("sportType") or {}).get("sportTypeKey")
        workouts.append(workout)
    return workouts


def register(mcp: FastMCP) -> None:
    mcp.tool(annotations=READ_ONLY, title="Get training status")(get_training_status)
    mcp.tool(annotations=READ_ONLY, title="Get training readiness")(get_training_readiness)
    mcp.tool(annotations=READ_ONLY, title="Get VO2 max and fitness age")(get_max_metrics)
    mcp.tool(annotations=READ_ONLY, title="Get race predictions")(get_race_predictions)
    mcp.tool(annotations=READ_ONLY, title="Get personal records")(get_personal_records)
    mcp.tool(annotations=READ_ONLY, title="Get goals")(get_goals)
    mcp.tool(annotations=READ_ONLY, title="Get earned badges")(get_earned_badges)
    mcp.tool(annotations=READ_ONLY, title="List saved workouts")(get_workouts)
