"""The account itself: connection, profile and zones, devices, gear, achievements, golf."""

from collections.abc import Callable
from typing import Annotated, Any, Literal

from garminconnect import Garmin
from pydantic import Field

from ..errors import NoDataError
from ..shaping import compact, grams_to_kg, pick
from ..toolbox import Day, ItemId, Limit, Offset, Toolbox, gear_ids

AchievementKind = Literal[
    "personal_records",
    "earned_badges",
    "badges_in_progress",
    "active_goals",
    "future_goals",
    "past_goals",
    "badge_challenges",
    "open_badge_challenges",
    "active_group_challenges",
    "past_group_challenges",
]
# Each takes a zero-based offset and a limit. Garmin counts badge challenges from one.
_ACHIEVEMENTS: dict[str, Callable[[Garmin, int, int], Any]] = {
    "personal_records": lambda api, offset, limit: _page(api.get_personal_record(), offset, limit),
    "earned_badges": lambda api, offset, limit: _page(api.get_earned_badges(), offset, limit),
    "badges_in_progress": lambda api, offset, limit: _page(
        api.get_in_progress_badges(), offset, limit
    ),
    "active_goals": lambda api, offset, limit: _page(
        api.get_goals("active", limit=offset + limit), offset, limit
    ),
    "future_goals": lambda api, offset, limit: _page(
        api.get_goals("future", limit=offset + limit), offset, limit
    ),
    "past_goals": lambda api, offset, limit: _page(
        api.get_goals("past", limit=offset + limit), offset, limit
    ),
    "badge_challenges": lambda api, offset, limit: api.get_badge_challenges(offset + 1, limit),
    "open_badge_challenges": lambda api, offset, limit: api.get_available_badge_challenges(
        offset + 1, limit
    ),
    "active_group_challenges": lambda api, offset, limit: _page(
        api.get_active_adhoc_challenges(), offset, limit
    ),
    "past_group_challenges": lambda api, offset, limit: api.get_adhoc_challenges(offset, limit),
}


def _page(items: Any, offset: int, limit: int) -> Any:
    """Cut a page out of a list that Garmin only returns whole."""
    if not isinstance(items, list):
        return items
    return {"total": len(items), "items": items[offset : offset + limit]}


def _without_capabilities(device: dict[str, Any]) -> dict[str, Any]:
    """Drop the yes/no flags for everything a device model can do; there are over a hundred."""
    return {name: value for name, value in device.items() if not isinstance(value, bool)}


def register(toolbox: Toolbox) -> None:
    garmin = toolbox.garmin

    @toolbox.read("Connection status")
    async def get_connection_status() -> Any:
        """Check that the server can reach Garmin Connect, when the watch last synced, and
        what today's date is for the user. Use it to find out why data is missing."""
        try:
            # The only request here that fails when Garmin does not answer.
            last_sync = compact(await garmin.call(lambda api: api.get_device_last_used()))
        except NoDataError:
            last_sync = None
        return {
            "connected": True,
            "now": await garmin.call(lambda api: api.now().isoformat(timespec="minutes")),
            "timezone": await garmin.call(lambda api: api.get_user_timezone())
            or "not set in Garmin; using this computer's",
            "units": await garmin.call(lambda api: api.get_unit_system()),
            "access": garmin.settings.access.name.lower(),
            "last_sync": last_sync or "No device has synced",
        }

    @toolbox.read("Profile and zones")
    async def get_profile() -> Any:
        """Return body measurements, thresholds, and the heart rate and power zones the watch
        uses."""
        found = await garmin.gather(
            {
                "profile": lambda api: api.get_user_profile(),
                "heart_rate_zones": lambda api: api.get_heart_rate_zones_v2(),
                "power_zones": lambda api: api.get_power_zones(),
            }
        )
        settings = found["profile"]
        if isinstance(settings, dict) and "userData" in settings:
            found["profile"] = {
                **grams_to_kg(settings["userData"]),
                **pick(settings, ("userSleep",)),
            }
        return compact(found)

    @toolbox.read("Strength maxes")
    async def get_one_rep_maxes(date: Day = "today") -> Any:
        """Return the estimated one-rep max for each strength exercise."""
        day = (await garmin.day(date)).isoformat()
        found = await garmin.call(lambda api: api.get_one_rep_max(day))
        return {"date": day, "one_rep_maxes": compact(found) or "None estimated yet"}

    @toolbox.read("Gear")
    async def get_gear(
        gear_uuid: Annotated[
            str | None,
            Field(
                min_length=32,
                max_length=36,
                description="Give one to get its totals instead of the list",
            ),
        ] = None,
        limit: Limit = 50,
        offset: Offset = 0,
    ) -> Any:
        """List shoes, bikes and other gear, or return the totals (distance, number of
        activities) of one piece."""
        if gear_uuid:
            newer, older = gear_ids(gear_uuid)
            details = await garmin.gather(
                {
                    "gear": lambda api: api.get_gear_details(newer),
                    # The library answers with nothing if Garmin does not know this gear.
                    "totals": lambda api: api.get_gear_stats(older) or {"unavailable": "No totals"},
                }
            )
            return compact(details)
        found = await garmin.call(lambda api: api.get_gear_list(offset, limit)) or []
        return {
            "next_offset": offset + limit if len(found) == limit else None,
            "gear": compact(found),
        }

    @toolbox.read("Devices")
    async def get_devices(
        device_id: Annotated[
            ItemId | None, Field(description="Give one to get its settings and solar data")
        ] = None,
    ) -> Any:
        """List Garmin devices with firmware and last sync, or return the settings (alarms,
        sensors, screens) and today's solar charging of one device."""
        if device_id is None:
            found = await garmin.call(lambda api: api.get_devices()) or []
            return {"devices": compact([_without_capabilities(device) for device in found])}
        device = str(device_id)
        today = (await garmin.day("today")).isoformat()
        return compact(
            await garmin.gather(
                {
                    "settings": lambda api: api.get_device_settings(device),
                    "solar": lambda api: api.get_device_solar_data(device, today),
                }
            ),
            max_points=48,
        )

    @toolbox.read("Records, badges, goals and challenges")
    async def get_achievements(
        kind: Annotated[AchievementKind, Field(description="Which list to return")],
        limit: Limit = 30,
        offset: Offset = 0,
    ) -> Any:
        """Return personal records, badges, goals or challenges. Running records by typeId:
        1 = 1 km, 2 = 1 mile, 3 = 5 km, 4 = 10 km, 5 = half marathon, 6 = marathon (value in
        seconds), 7 = longest run (value in meters)."""
        found = await garmin.call(lambda api: _ACHIEVEMENTS[kind](api, offset, limit))
        return {"kind": kind, "data": compact(found) or "None"}

    @toolbox.read("Golf")
    async def get_golf(
        scorecard_id: Annotated[
            ItemId | None, Field(description="Give one to get that round hole by hole")
        ] = None,
        include_shots: Annotated[
            bool, Field(description="Also return every shot of that round")
        ] = False,
        limit: Limit = 20,
        offset: Offset = 0,
    ) -> Any:
        """List golf rounds with the player's handicap and statistics, or return one round."""
        if scorecard_id is None:
            return compact(
                await garmin.gather(
                    {
                        "player": lambda api: api.get_golf_user_stats(),
                        "rounds": lambda api: api.get_golf_summary(offset, limit),
                    }
                )
            )
        calls: dict[str, Callable[[Garmin], Any]] = {
            "scorecard": lambda api: api.get_golf_scorecard(scorecard_id)
        }
        if include_shots:
            calls["shots"] = lambda api: api.get_golf_shot_data(scorecard_id)
        return compact(await garmin.gather(calls))
