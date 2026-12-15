"""Resources: ready-made views that a user can attach to a chat without a tool call."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from garminconnect import Garmin, GarminConnectConnectionError
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError

from .client import GarminClient
from .errors import GarminMcpError, NoDataError, translate
from .shaping import compact, grams_to_kg, to_json
from .tools.activities import summarize

_SAMPLES = 96  # one per quarter of an hour
_BADGES = 50  # people collect hundreds, and a resource cannot be asked for less


@dataclass(frozen=True)
class View:
    """A resource that reads one thing for a given day (today)."""

    uri: str
    name: str
    description: str
    read: Callable[[Garmin, str], Any]


def _last_activity(api: Garmin, _day: str) -> Any:
    latest = api.get_last_activity()
    return api.get_activity(str(latest["activityId"])) if latest else None


def _body_composition(api: Garmin, day: str) -> Any:
    return grams_to_kg(api.get_latest_weight(day))


def _newest_badges(api: Garmin, _day: str) -> Any:
    badges = api.get_earned_badges() or []
    newest = sorted(badges, key=lambda badge: str(badge.get("badgeEarnedDate")), reverse=True)
    return {"total": len(badges), "newest": newest[:_BADGES]} if badges else None


def _solar(api: Garmin, day: str) -> Any:
    """Solar data belongs to a device, so ask every one that may have a panel."""
    found = {}
    for device in api.get_devices() or []:
        if not device.get("deviceId") or _has_no_panel(device):
            continue
        try:
            data = api.get_device_solar_data(str(device["deviceId"]), day)
        except GarminConnectConnectionError as exc:
            if not isinstance(translate(exc), NoDataError):
                raise
        else:
            found[device.get("productDisplayName") or str(device["deviceId"])] = data
    return found


def _has_no_panel(device: dict[str, Any]) -> bool:
    return any(value is False for name, value in device.items() if "solar" in name.lower())


VIEWS = (
    View(
        "garmin://activities/recent",
        "Recent activities",
        "The last 10 activities",
        lambda api, day: [summarize(item) for item in api.search_activities(0, 10) or []],
    ),
    View(
        "garmin://activities/last", "Last activity", "The latest activity in full", _last_activity
    ),
    View(
        "garmin://stats/daily",
        "Daily stats",
        "Today's steps, calories, distance, stress and Body Battery",
        lambda api, day: api.get_stats(day),
    ),
    View(
        "garmin://health/heart-rate",
        "Heart rate",
        "Today's heart rate",
        lambda api, day: api.get_heart_rates(day),
    ),
    View(
        "garmin://health/resting-heart-rate",
        "Resting heart rate",
        "Today's resting heart rate",
        lambda api, day: api.get_rhr_day(day),
    ),
    View(
        "garmin://health/hrv",
        "Heart rate variability",
        "Last night's HRV and its status",
        lambda api, day: api.get_hrv_data(day),
    ),
    View(
        "garmin://health/sleep",
        "Sleep",
        "Last night's sleep",
        lambda api, day: api.get_sleep_data(day),
    ),
    View(
        "garmin://health/stress",
        "Stress",
        "Today's stress and Body Battery",
        lambda api, day: api.get_stress_data(day),
    ),
    View(
        "garmin://health/body-composition",
        "Body composition",
        "The latest weight and body composition",
        _body_composition,
    ),
    View(
        "garmin://health/respiration",
        "Respiration",
        "Today's respiration rate",
        lambda api, day: api.get_respiration_data(day),
    ),
    View(
        "garmin://health/spo2",
        "Blood oxygen",
        "Today's SpO2",
        lambda api, day: api.get_spo2_data(day),
    ),
    View(
        "garmin://health/hydration",
        "Hydration",
        "Today's water intake and goal",
        lambda api, day: api.get_hydration_data(day),
    ),
    View(
        "garmin://fitness/training-status",
        "Training status",
        "Training status and load",
        lambda api, day: api.get_training_status(day),
    ),
    View(
        "garmin://fitness/max-metrics",
        "Max metrics",
        "The latest VO2 max and fitness age",
        lambda api, day: api.get_max_metrics_latest(day),
    ),
    View(
        "garmin://fitness/personal-records",
        "Personal records",
        "Personal bests",
        lambda api, day: api.get_personal_record(),
    ),
    View(
        "garmin://goals/active", "Active goals", "Current goals", lambda api, day: api.get_goals()
    ),
    View(
        "garmin://badges/earned",
        "Earned badges",
        f"The {_BADGES} badges earned last",
        _newest_badges,
    ),
    View(
        "garmin://device/info",
        "Devices",
        "Garmin devices on this account",
        lambda api, day: [
            {name: value for name, value in device.items() if not isinstance(value, bool)}
            for device in api.get_devices() or []
        ],
    ),
    View("garmin://device/solar", "Solar charging", "Today's solar charging per device", _solar),
)


def register_all(server: MCPServer, garmin: GarminClient) -> None:
    for view in VIEWS:
        server.resource(
            view.uri,
            name=view.name,
            description=view.description,
            mime_type="application/json",
        )(_reader(garmin, view))


def _reader(garmin: GarminClient, view: View) -> Callable[[], Awaitable[str]]:
    async def read() -> str:
        try:
            data = await garmin.call(lambda api: view.read(api, api.today().isoformat()))
            return to_json(compact(data, max_points=_SAMPLES) or "No data")
        except GarminMcpError as exc:
            raise ResourceError(str(exc)) from exc

    return read
