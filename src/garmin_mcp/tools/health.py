"""Health and wellness tools, including the two write tools."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from ..client import call
from ..models import SleepSummary
from . import READ_ONLY, WRITE, date_range_arg, parse_date_arg, pick

HealthDataType = Literal[
    "sleep", "stress", "heart_rate", "hrv", "spo2", "respiration", "hydration"
]

_FETCHERS: dict[str, str] = {
    "sleep": "get_sleep_data",
    "stress": "get_stress_data",
    "heart_rate": "get_heart_rates",
    "hrv": "get_hrv_data",
    "spo2": "get_spo2_data",
    "respiration": "get_respiration_data",
    "hydration": "get_hydration_data",
}

# Per-day payloads carry minute-resolution sensor arrays; over a month-long
# range that is hundreds of thousands of tokens. Tools keep the daily
# aggregates and leave full resolution to the garmin://<type>/{date} resources.
_SUMMARY_KEYS: dict[str, tuple[str, ...]] = {
    "stress": ("avgStressLevel", "maxStressLevel"),
    "heart_rate": (
        "restingHeartRate",
        "minHeartRate",
        "maxHeartRate",
        "lastSevenDaysAvgRestingHeartRate",
    ),
    "spo2": ("averageSpO2", "lowestSpO2", "latestSpO2", "avgSleepSpO2"),
    "respiration": (
        "avgSleepRespirationValue",
        "avgWakingRespirationValue",
        "highestRespirationValue",
        "lowestRespirationValue",
    ),
    "hydration": ("valueInML", "goalInML", "sweatLossInML"),
}


def summarize_health_day(data_type: str, raw: dict[str, Any], day: date) -> dict[str, Any]:
    """Reduce one day's payload to its aggregates."""
    if data_type == "sleep":
        return SleepSummary.from_garmin(raw, day.isoformat()).model_dump(exclude={"date"})
    if data_type == "hrv":
        return {"hrv_summary": raw.get("hrvSummary") or {}}
    return pick(raw, _SUMMARY_KEYS[data_type])


async def get_sleep(date: str | None = None, include_raw: bool = False) -> dict[str, Any]:
    """Get the sleep summary for a night (date is the wake-up day, defaults
    to today): duration, sleep stages, score, SpO2, respiration, HRV.

    Set include_raw=true for full-resolution data (per-minute sleep levels
    and movement); the raw payload is very large.
    """
    day = parse_date_arg(date)
    raw = await call("get_sleep_data", day.isoformat()) or {}
    if include_raw:
        return raw
    return SleepSummary.from_garmin(raw, day.isoformat()).model_dump()


async def get_health_data_range(
    data_type: HealthDataType, start_date: str, end_date: str
) -> list[dict[str, Any]]:
    """Get daily summaries of a health metric for each day in a range
    (inclusive). Maximum 31 days per request; chunk longer ranges.

    Returns aggregates only. For full-resolution single-day data, read the
    garmin://<type>/{date} resource instead.
    """
    days = date_range_arg(start_date, end_date)
    results: list[dict[str, Any]] = []
    for day in days:
        raw = await call(_FETCHERS[data_type], day.isoformat())
        if not raw:
            continue
        summary = summarize_health_day(data_type, raw, day)
        results.append({"date": day.isoformat(), **summary})
    return results


async def get_body_composition(
    start_date: str | None = None, end_date: str | None = None
) -> Any:
    """Get weight and body composition entries for a date range. Defaults to
    the last 30 days ending today."""
    end = parse_date_arg(end_date, "end_date")
    start = (
        parse_date_arg(start_date, "start_date")
        if start_date
        else end - timedelta(days=30)
    )
    return await call("get_body_composition", start.isoformat(), end.isoformat())


async def log_weight(weight: float, unit: Literal["kg", "lbs"] = "kg") -> str:
    """Log a body weight measurement to Garmin Connect, timestamped now."""
    await call("add_weigh_in", weight=weight, unitKey=unit)
    return f"Logged weight: {weight} {unit}."


async def log_hydration(amount_ml: float, date: str | None = None) -> str:
    """Log water intake in milliliters (negative values subtract). Defaults
    to today."""
    day = parse_date_arg(date)
    await call("add_hydration_data", amount_ml, cdate=day.isoformat())
    return f"Logged hydration: {amount_ml} ml on {day.isoformat()}."


def register(mcp: FastMCP) -> None:
    mcp.tool(annotations=READ_ONLY, title="Get sleep summary")(get_sleep)
    mcp.tool(annotations=READ_ONLY, title="Get health data for date range")(
        get_health_data_range
    )
    mcp.tool(annotations=READ_ONLY, title="Get body composition")(get_body_composition)
    mcp.tool(annotations=WRITE, title="Log weight")(log_weight)
    mcp.tool(annotations=WRITE, title="Log hydration")(log_hydration)
