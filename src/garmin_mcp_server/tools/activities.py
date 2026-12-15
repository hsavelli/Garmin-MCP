"""Recorded activities: finding, inspecting, exporting and editing them."""

import contextlib
import difflib
import os
import secrets
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

import anyio.to_thread
from garminconnect import Garmin, parse_activity_detail_metrics
from pydantic import Field

from ..client import Call, GarminClient
from ..errors import InvalidRequestError, NoDataError
from ..shaping import compact, is_location, pick, table
from ..toolbox import EndDate, ItemId, Limit, LocalTime, Offset, StartDate, Toolbox, gear_ids

_ROOT_ACTIVITY_TYPE = 17  # "all", the parent of every top-level type
MAX_COUNTED = 3000
_ON_FOOT = ("running", "walking", "hiking")
# Short names people (and version 1 of this server) use for Garmin's type keys.
_TYPE_ALIASES = {"strength": "strength_training", "biking": "cycling"}

Section = Literal[
    "splits",
    "typed_splits",
    "hr_zones",
    "power_zones",
    "weather",
    "exercise_sets",
    "workout_steps",
    "gear",
    "personal_records",
]
SECTIONS: dict[Section, Callable[[Garmin, str], Any]] = {
    "splits": lambda api, item: api.get_activity_splits(item),
    "typed_splits": lambda api, item: api.get_activity_typed_splits(item),
    "hr_zones": lambda api, item: api.get_activity_hr_in_timezones(item),
    "power_zones": lambda api, item: api.get_activity_power_in_timezones(item),
    "weather": lambda api, item: api.get_activity_weather(item),
    "exercise_sets": lambda api, item: api.get_activity_exercise_sets(item),
    "workout_steps": lambda api, item: api.get_activity_step_details(item),
    "gear": lambda api, item: api.get_activity_gear_v2(item),
    "personal_records": lambda api, item: api.get_personal_records_for_activity(item),
}

ExportFormat = Literal["gpx", "tcx", "kml", "csv", "original"]
_FORMATS: dict[ExportFormat, tuple[Garmin.ActivityDownloadFormat, str]] = {
    "gpx": (Garmin.ActivityDownloadFormat.GPX, "gpx"),
    "tcx": (Garmin.ActivityDownloadFormat.TCX, "tcx"),
    "kml": (Garmin.ActivityDownloadFormat.KML, "kml"),
    "csv": (Garmin.ActivityDownloadFormat.CSV, "csv"),
    "original": (Garmin.ActivityDownloadFormat.ORIGINAL, "zip"),
}


def summarize(activity: dict[str, Any]) -> dict[str, Any]:
    """Return the facts worth listing about an activity, in readable units."""
    kind = (activity.get("activityType") or {}).get("typeKey") or ""
    distance = activity.get("distance") or 0
    duration = activity.get("duration") or 0
    summary: dict[str, Any] = {
        "id": activity.get("activityId"),
        "name": activity.get("activityName"),
        "type": kind,
        "start": activity.get("startTimeLocal"),
        "duration_minutes": round(duration / 60, 1),
        "distance_km": round(distance / 1000, 2) if distance else None,
        "elevation_gain_m": _rounded(activity.get("elevationGain")),
        "calories": _rounded(activity.get("calories")),
        "avg_hr": activity.get("averageHR"),
        "max_hr": activity.get("maxHR"),
        "avg_power_w": _rounded(activity.get("avgPower")),
        "training_load": _rounded(activity.get("activityTrainingLoad")),
        "aerobic_effect": activity.get("aerobicTrainingEffect"),
        "anaerobic_effect": activity.get("anaerobicTrainingEffect"),
        "training_effect": activity.get("trainingEffectLabel"),
        "location": activity.get("locationName"),
        "favorite": activity.get("favorite") or None,
        "personal_record": activity.get("pr") or None,
    }
    if distance and duration:
        if any(word in kind for word in _ON_FOOT):
            minutes, seconds = divmod(round(duration / (distance / 1000)), 60)
            summary["pace_per_km"] = f"{minutes}:{seconds:02d}"
        else:
            summary["avg_speed_kmh"] = round(distance / duration * 3.6, 1)
    return {name: value for name, value in summary.items() if value not in (None, "")}


def _rounded(value: Any) -> int | None:
    return round(value) if isinstance(value, int | float) else None


def _search(offset: int, limit: int, filters: dict[str, Any]) -> Call[list[dict[str, Any]]]:
    return lambda api: api.search_activities(offset, limit, **filters)


def _section(name: Section, item: str) -> Call[Any]:
    return lambda api: SECTIONS[name](api, item)


async def _all_activities(garmin: GarminClient, filters: dict[str, Any]) -> list[dict[str, Any]]:
    """Page through every matching activity.

    Stops at an empty page instead of a short one, because Garmin may return fewer than
    asked for. Keyed by id, because an activity synced meanwhile shifts the pages.
    """
    found: dict[Any, dict[str, Any]] = {}
    offset = 0
    while offset < MAX_COUNTED:
        page = await garmin.call(_search(offset, 100, filters))
        if not page:
            return list(found.values())
        found |= {activity.get("activityId"): activity for activity in page}
        offset += len(page)
    raise InvalidRequestError(
        f"There are more than {MAX_COUNTED} activities in this range. Ask for a shorter one."
    )


def _grouped(activities: list[dict[str, Any]], group_by: str) -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for activity in activities:
        groups.setdefault(_group_name(activity, group_by), []).append(activity)
    if group_by == "type":
        return dict(sorted(groups.items(), key=lambda group: -len(group[1])))
    return dict(sorted(groups.items()))


def _group_name(activity: dict[str, Any], group_by: str) -> str:
    if group_by == "type":
        return (activity.get("activityType") or {}).get("typeKey") or "unknown"
    day = str(activity.get("startTimeLocal") or "")[:10]
    if group_by == "week":
        with contextlib.suppress(ValueError):
            parsed = date.fromisoformat(day)
            return (parsed - timedelta(days=parsed.weekday())).isoformat()
        return "unknown"
    return (day[:7] if group_by == "month" else day[:4]) or "unknown"


def _add_up(activities: list[dict[str, Any]]) -> dict[str, Any]:
    def total(name: str) -> float:
        values = (activity.get(name) for activity in activities)
        return sum(value for value in values if isinstance(value, int | float))

    return {
        "count": len(activities),
        "distance_km": round(total("distance") / 1000, 2),
        "duration_hours": round(total("duration") / 3600, 2),
        "elevation_gain_m": round(total("elevationGain")),
        "calories": round(total("calories")),
        "training_load": round(total("activityTrainingLoad")),
    }


def _zone(name: str | None) -> ZoneInfo:
    if not name:
        raise InvalidRequestError(
            "Garmin did not say which time zone the user is in. Ask the user and give time_zone."
        )
    try:
        return ZoneInfo(name)
    except (OSError, ValueError, LookupError):
        raise InvalidRequestError(
            f"{name!r} is not a time zone. Use a name such as Europe/Paris."
        ) from None


class ActivityTypes:
    """Garmin's activity types, fetched once."""

    def __init__(self, garmin: GarminClient) -> None:
        self._garmin = garmin
        self._types: dict[str, dict[str, Any]] = {}

    async def find(self, name: str) -> dict[str, Any]:
        key = name.strip().lower().replace(" ", "_")
        key = _TYPE_ALIASES.get(key, key)
        if not self._types:
            found: Any = await self._garmin.call(lambda api: api.get_activity_types())
            self._types = {
                item["typeKey"]: item
                for item in found or []
                if isinstance(item, dict) and item.get("typeKey")
            }
        if key not in self._types:
            close = difflib.get_close_matches(key, self._types, n=5, cutoff=0.5)
            hint = f" Did you mean: {', '.join(close)}?" if close else ""
            raise InvalidRequestError(f"Garmin has no activity type {key!r}.{hint}")
        return self._types[key]

    async def filters(self, name: str) -> dict[str, str]:
        """Garmin filters on a top-level type plus, for anything below it, a sub-type."""
        found = await self.find(name)
        parent = next(
            (t for t in self._types.values() if t.get("typeId") == found.get("parentTypeId")), None
        )
        if parent is None or parent.get("typeId") == _ROOT_ACTIVITY_TYPE:
            return {"activityType": found["typeKey"]}
        return {"activityType": parent["typeKey"], "activitySubType": found["typeKey"]}


def _save_export(folder: Path, name: str, content: bytes) -> Path:
    """Write an export readable by this user only.

    The name is built by this server, and the final rename replaces whatever is at the
    target, including a symlink, instead of writing through it.
    """
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = folder / name
    partial = folder / f".{name}.{secrets.token_hex(8)}.part"
    handle = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(content)
        partial.replace(target)
    except BaseException:
        with contextlib.suppress(OSError):
            partial.unlink()
        raise
    return target


def register(toolbox: Toolbox) -> None:
    garmin = toolbox.garmin
    types = ActivityTypes(garmin)

    @toolbox.read("List activities")
    async def list_activities(
        start_date: StartDate = None,
        end_date: EndDate = None,
        activity_type: Annotated[
            str | None,
            Field(
                max_length=60,
                description="For example running, trail_running, cycling, lap_swimming, "
                "strength_training, yoga",
            ),
        ] = None,
        search: Annotated[
            str | None, Field(max_length=100, description="Text in the activity name")
        ] = None,
        favorites_only: bool = False,
        limit: Limit = 20,
        offset: Offset = 0,
    ) -> Any:
        """List recorded activities, newest first, with pace, heart rate and training effect.
        Without dates it searches the whole history."""
        filters: dict[str, Any] = {}
        if start_date or end_date:
            last = await garmin.day(end_date or "today")
            filters["endDate"] = last.isoformat()
            if start_date:
                first = await garmin.day(start_date)
                if first > last:
                    raise InvalidRequestError(f"start_date {first} is after end_date {last}")
                filters["startDate"] = first.isoformat()
        if activity_type:
            filters |= await types.filters(activity_type)
        if search:
            filters["search"] = search
        if favorites_only:
            filters["favorite"] = 1
        found = await garmin.call(_search(offset, limit, filters)) or []
        return {
            "count": len(found),
            "next_offset": offset + limit if len(found) == limit else None,
            "activities": [summarize(activity) for activity in found],
        }

    @toolbox.read("Activity details")
    async def get_activity_details(
        activity_id: Annotated[ItemId, Field(description="The id from list_activities")],
        include: Annotated[
            list[Section],
            Field(description="Extra sections. Ask only for what the question needs"),
        ] = ["splits", "hr_zones"],  # noqa: B006 - pydantic copies it; shown in the schema
        include_gps: Annotated[
            bool, Field(description="Include coordinates, which can reveal the user's home")
        ] = False,
    ) -> Any:
        """Return everything about one activity: totals, training effect, running dynamics,
        and the sections asked for. Garmin does not say in which unit the weights in
        exercise_sets are; values in the thousands are grams."""
        item = str(activity_id)
        activity = await garmin.call(lambda api: api.get_activity(item))
        if not activity or not isinstance(activity, dict):
            raise NoDataError(f"Garmin returned nothing for activity {item}")
        extra = await garmin.gather({name: _section(name, item) for name in include}, optional=True)
        result = {
            **pick(activity, ("activityId", "activityName", "description", "locationName")),
            "type": (activity.get("activityTypeDTO") or {}).get("typeKey"),
            "event_type": (activity.get("eventTypeDTO") or {}).get("typeKey"),
            "summary": activity.get("summaryDTO"),
            "about": pick(
                activity.get("metadataDTO"),
                ("favorite", "lapCount", "personalRecord", "associatedWorkoutId", "manufacturer"),
            ),
            **extra,
        }
        shaped = compact(result, locations=include_gps)
        splits = shaped.get("splits")
        if isinstance(splits, dict) and "lapDTOs" in splits:
            shaped["splits"] = table(splits["lapDTOs"])
        return shaped

    @toolbox.read("Activity samples")
    async def get_activity_timeseries(
        activity_id: Annotated[ItemId, Field(description="The id from list_activities")],
        metrics: Annotated[
            list[str] | None,
            Field(
                max_length=30,
                description="For example directHeartRate, directSpeed, directPower, "
                "directElevation, sumDistance. Leave out to get every recorded metric",
            ),
        ] = None,
        max_points: Annotated[int, Field(ge=10, le=1000)] = 100,
        include_gps: Annotated[
            bool, Field(description="Include coordinates, which can reveal the user's home")
        ] = False,
    ) -> Any:
        """Return samples recorded during an activity (heart rate, speed, power, elevation and
        so on), for questions about how effort changed. Garmin thins them to max_points."""
        item = str(activity_id)
        details = await garmin.call(
            lambda api: api.get_activity_details(item, maxchart=max_points, maxpoly=0)
        )
        samples = [
            compact(sample, locations=include_gps)
            for sample in parse_activity_detail_metrics(details or {})
        ]
        available = list(dict.fromkeys(name for sample in samples for name in sample))
        if not samples:
            return {"activityId": activity_id, "samples": "No samples recorded"}
        if metrics:
            unknown = [name for name in metrics if name not in available]
            if not include_gps and any(is_location(name) for name in unknown):
                raise InvalidRequestError(
                    "Coordinates are left out unless include_gps is true. Available without "
                    f"them: {', '.join(available)}"
                )
            if unknown:
                raise InvalidRequestError(
                    f"Not recorded in this activity: {', '.join(unknown)}. "
                    f"Available: {', '.join(available)}"
                )
            samples = [{name: sample.get(name) for name in metrics} for sample in samples]
        units = {
            descriptor.get("key"): (descriptor.get("unit") or {}).get("key")
            for descriptor in details.get("metricDescriptors") or []
        }
        return {
            "activityId": activity_id,
            "units": {name: units[name] for name in (metrics or available) if units.get(name)},
            "samples": table(samples),
        }

    @toolbox.read("Activity totals")
    async def get_activity_totals(
        start_date: StartDate = None,
        end_date: EndDate = None,
        activity_type: Annotated[
            str | None, Field(max_length=60, description="Only count this type")
        ] = None,
        group_by: Annotated[
            Literal["type", "week", "month", "year"],
            Field(description="One row per activity type, or per period. Weeks start on Monday"),
        ] = "type",
    ) -> Any:
        """Add up activities over a period: count, distance, time, elevation gain, calories and
        training load. Covers the last 28 days by default. Use this instead of adding up
        list_activities."""
        first, last = await garmin.date_range(start_date, end_date, default_days=28, max_days=3660)
        filters: dict[str, Any] = {
            "startDate": first.isoformat(),
            "endDate": last.isoformat(),
            "excludeChildren": True,  # the legs of a triathlon are part of its total
        }
        if activity_type:
            filters |= await types.filters(activity_type)
        activities = await _all_activities(garmin, filters)
        return {
            "start_date": first.isoformat(),
            "end_date": last.isoformat(),
            "total": _add_up(activities),
            f"by_{group_by}": [
                {group_by: name, **_add_up(members)}
                for name, members in _grouped(activities, group_by).items()
            ],
        }

    @toolbox.write("Export activity file", repeatable=True)
    async def export_activity(
        activity_id: Annotated[ItemId, Field(description="The id from list_activities")],
        file_format: Annotated[
            ExportFormat, Field(description="'original' is a zip holding the FIT file")
        ] = "gpx",
    ) -> Any:
        """Save an activity as a file in this server's export folder on the user's computer,
        and return where it is. The file contains the full GPS track."""
        kind, suffix = _FORMATS[file_format]
        content = await garmin.call(
            lambda api: api.download_activity(str(activity_id), dl_fmt=kind)
        )
        if not content:
            raise InvalidRequestError(f"Garmin has no {file_format} file for this activity")
        folder = garmin.settings.export_dir
        try:
            path = await anyio.to_thread.run_sync(
                _save_export, folder, f"activity_{activity_id}.{suffix}", content
            )
        except OSError as exc:
            raise InvalidRequestError(
                f"Could not write to the export folder {folder}: {exc.strerror}"
            ) from exc
        return {"saved_to": str(path), "bytes": len(content)}

    @toolbox.write("Edit activity", repeatable=True)
    async def update_activity(
        activity_id: Annotated[ItemId, Field(description="The id from list_activities")],
        name: Annotated[str | None, Field(min_length=1, max_length=200)] = None,
        description: Annotated[str | None, Field(max_length=2000)] = None,
        favorite: bool | None = None,
        activity_type: Annotated[
            str | None, Field(max_length=60, description="New type, for example trail_running")
        ] = None,
    ) -> Any:
        """Change an activity's name, description, favorite mark or type. Only the fields
        given are changed."""
        fields: dict[str, Any] = {}
        if name is not None:
            fields["activityName"] = name
        if description is not None:
            fields["description"] = description
        if favorite is not None:
            fields["metadataDTO"] = {"favorite": favorite}
        if activity_type is not None:
            found = await types.find(activity_type)
            fields["activityTypeDTO"] = pick(found, ("typeId", "typeKey", "parentTypeId"))
        if not fields:
            raise InvalidRequestError("Nothing to change: give at least one field")
        await garmin.call(lambda api: api.update_activity(activity_id, fields), write=True)
        return {"updated": activity_id, "fields": sorted(fields)}

    @toolbox.write("Add activity by hand")
    async def create_manual_activity(
        name: Annotated[str, Field(min_length=1, max_length=200)],
        activity_type: Annotated[
            str, Field(max_length=60, description="For example running, cycling, yoga")
        ],
        duration_minutes: Annotated[int, Field(ge=1, le=7 * 24 * 60)],
        start_time: Annotated[
            LocalTime,
            Field(description="Local start as YYYY-MM-DDTHH:MM. Leave out for one that just ended"),
        ] = None,
        distance_km: Annotated[float, Field(ge=0, le=5000)] = 0,
        time_zone: Annotated[
            str | None,
            Field(
                max_length=60,
                description="Where it took place, for example Europe/Paris. Defaults to the "
                "time zone in the Garmin profile",
            ),
        ] = None,
    ) -> Any:
        """Add an activity that was not recorded on a device. It is created as private."""
        found = await types.find(activity_type)
        zone = _zone(time_zone or await garmin.call(lambda api: api.get_user_timezone()))

        def create(api: Garmin) -> Any:
            just_ended = api.now().astimezone(zone) - timedelta(minutes=duration_minutes)
            start = datetime.fromisoformat(start_time) if start_time else just_ended
            return api.create_manual_activity(
                f"{start:%Y-%m-%dT%H:%M:%S}.000",
                zone.key,
                found["typeKey"],
                distance_km,
                duration_minutes,
                name,
            )

        return {"created": compact(pick(await garmin.call(create, write=True), _CREATED_FIELDS))}

    @toolbox.write("Link gear to activity", repeatable=True)
    async def set_activity_gear(
        activity_id: Annotated[ItemId, Field(description="The id from list_activities")],
        gear_uuid: Annotated[
            str, Field(min_length=32, max_length=36, description="The uuid from get_gear")
        ],
        linked: Annotated[bool, Field(description="False removes the gear from it")] = True,
    ) -> Any:
        """Record which shoes, bike or other gear was used for an activity."""
        _, gear = gear_ids(gear_uuid)
        await garmin.call(
            lambda api: (
                api.add_gear_to_activity(gear, activity_id)
                if linked
                else api.remove_gear_from_activity(gear, activity_id)
            ),
            write=True,
        )
        return {"activityId": activity_id, "gear": gear_uuid, "linked": linked}


_CREATED_FIELDS = ("activityId", "activityName")
