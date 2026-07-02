"""MCP resources: full-resolution Garmin payloads.

Tools return curated summaries to keep model context small; resources are the
escape hatch for complete raw data. Date-parameterized templates accept
YYYY-MM-DD, 'today', or 'yesterday'.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.fastmcp import FastMCP

from .client import call
from .dates import parse_date

_JSON = "application/json"


def _dump(data: Any) -> str:
    return json.dumps(data, indent=2, default=str)


def register(mcp: FastMCP) -> None:
    # ---- static resources ----

    @mcp.resource("garmin://activities/recent", mime_type=_JSON,
                  description="The 10 most recent activities (raw payloads)")
    async def recent_activities() -> str:
        return _dump(await call("get_activities", 0, 10))

    @mcp.resource("garmin://devices", mime_type=_JSON,
                  description="Registered Garmin devices (raw payloads)")
    async def devices() -> str:
        return _dump(await call("get_devices"))

    @mcp.resource("garmin://personal-records", mime_type=_JSON,
                  description="Personal records")
    async def personal_records() -> str:
        return _dump(await call("get_personal_record"))

    @mcp.resource("garmin://goals/active", mime_type=_JSON,
                  description="Active goals")
    async def active_goals() -> str:
        return _dump(await call("get_goals", "active"))

    @mcp.resource("garmin://badges", mime_type=_JSON,
                  description="Earned badges (raw payloads)")
    async def badges() -> str:
        return _dump(await call("get_earned_badges"))

    # ---- activity templates ----

    @mcp.resource("garmin://activity/{activity_id}", mime_type=_JSON,
                  description="Full raw payload for one activity")
    async def activity(activity_id: str) -> str:
        return _dump(await call("get_activity", activity_id))

    @mcp.resource("garmin://activity/{activity_id}/splits", mime_type=_JSON,
                  description="Full raw splits for one activity")
    async def activity_splits(activity_id: str) -> str:
        return _dump(await call("get_activity_splits", activity_id))

    # ---- date templates ----

    def date_template(uri: str, method: str, description: str) -> None:
        name = uri.removeprefix("garmin://").split("/", 1)[0].replace("-", "_")

        @mcp.resource(uri, name=name, mime_type=_JSON, description=description)
        async def read(date: str) -> str:
            day = parse_date(date)
            return _dump(await call(method, day.isoformat()))

    date_template("garmin://stats/{date}", "get_stats",
                  "Full daily wellness stats for a date")
    date_template("garmin://steps/{date}", "get_steps_data",
                  "Intraday steps in 15-minute buckets for a date")
    date_template("garmin://sleep/{date}", "get_sleep_data",
                  "Full sleep data for a night, including per-minute levels")
    date_template("garmin://heart-rate/{date}", "get_heart_rates",
                  "Full heart rate data for a date, including intraday values")
    date_template("garmin://resting-heart-rate/{date}", "get_rhr_day",
                  "Resting heart rate for a date")
    date_template("garmin://hrv/{date}", "get_hrv_data",
                  "Full HRV data for a date, including readings")
    date_template("garmin://stress/{date}", "get_stress_data",
                  "Full stress data for a date, including intraday values")
    date_template("garmin://spo2/{date}", "get_spo2_data",
                  "Full SpO2 (blood oxygen) data for a date")
    date_template("garmin://respiration/{date}", "get_respiration_data",
                  "Full respiration data for a date")
    date_template("garmin://hydration/{date}", "get_hydration_data",
                  "Hydration intake for a date")
    date_template("garmin://training-status/{date}", "get_training_status",
                  "Training status for a date")
    date_template("garmin://training-readiness/{date}", "get_training_readiness",
                  "Training readiness for a date")
    date_template("garmin://max-metrics/{date}", "get_max_metrics",
                  "VO2 max and fitness age metrics for a date")

    @mcp.resource("garmin://body-composition/{date}", mime_type=_JSON,
                  description="Body composition entries for a single date")
    async def body_composition(date: str) -> str:
        day = parse_date(date).isoformat()
        return _dump(await call("get_body_composition", day, day))
