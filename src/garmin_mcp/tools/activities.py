"""Activity tools."""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from ..client import call
from ..models import ActivitySummary
from . import READ_ONLY, parse_date_arg, pick

ActivityType = Literal[
    "cycling",
    "running",
    "swimming",
    "multi_sport",
    "fitness_equipment",
    "hiking",
    "walking",
    "other",
]

_DETAIL_KEYS = (
    "activityId",
    "activityName",
    "description",
    "locationName",
    "summaryDTO",
    "splitSummaries",
)

_LAP_KEYS = (
    "lapIndex",
    "startTimeGMT",
    "distance",
    "duration",
    "movingDuration",
    "averageSpeed",
    "maxSpeed",
    "averageHR",
    "maxHR",
    "calories",
    "elevationGain",
    "elevationLoss",
    "averageRunCadence",
)


async def list_activities(
    limit: int = 10,
    activity_type: ActivityType | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[ActivitySummary]:
    """List activities as compact summaries.

    When start_date is given, activities are queried by date range
    server-side (so old activities are found regardless of how many newer
    ones exist). Otherwise the most recent activities are returned.
    Use get_activity_details for a specific activity.
    """
    limit = max(1, min(int(limit), 100))
    if end_date and not start_date:
        raise ToolError("start_date is required when end_date is provided.")

    if start_date:
        start = parse_date_arg(start_date, "start_date")
        end = parse_date_arg(end_date, "end_date") if end_date else None
        raw = await call(
            "get_activities_by_date",
            start.isoformat(),
            end.isoformat() if end else None,
            activity_type,
        )
    else:
        raw = await call("get_activities", 0, limit, activity_type)

    return [ActivitySummary.from_garmin(item) for item in (raw or [])[:limit]]


async def get_activity_details(
    activity_id: str, include_raw: bool = False
) -> dict[str, Any]:
    """Get details for one activity: name, location, and the full summaryDTO
    metrics (pace, HR, power, elevation, training effect, ...).

    Set include_raw=true only if the curated summary is missing a field you
    need; the raw payload is large.
    """
    raw = await call("get_activity", activity_id)
    if not raw:
        raise ToolError(f"Activity {activity_id} not found.")
    if include_raw:
        return raw
    details = pick(raw, _DETAIL_KEYS)
    details["activity_type"] = (raw.get("activityTypeDTO") or {}).get("typeKey")
    return details


async def get_activity_splits(
    activity_id: str, include_raw: bool = False
) -> dict[str, Any]:
    """Get per-lap splits (distance, duration, pace, HR) for an activity."""
    raw = await call("get_activity_splits", activity_id)
    if not raw:
        raise ToolError(f"No splits found for activity {activity_id}.")
    if include_raw:
        return raw
    return {
        "activityId": raw.get("activityId"),
        "laps": [pick(lap, _LAP_KEYS) for lap in raw.get("lapDTOs") or []],
    }


async def get_activity_hr_zones(activity_id: str) -> Any:
    """Get time spent in each heart rate zone for an activity."""
    return await call("get_activity_hr_in_timezones", activity_id)


def register(mcp: FastMCP) -> None:
    mcp.tool(annotations=READ_ONLY, title="List activities")(list_activities)
    mcp.tool(annotations=READ_ONLY, title="Get activity details")(get_activity_details)
    mcp.tool(annotations=READ_ONLY, title="Get activity splits")(get_activity_splits)
    mcp.tool(annotations=READ_ONLY, title="Get activity HR zones")(get_activity_hr_zones)
