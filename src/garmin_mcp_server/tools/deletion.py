"""Permanent deletion. Only registered when GARMIN_MCP_ACCESS is ``full``."""

from collections.abc import Callable
from typing import Annotated, Any, Literal

from garminconnect import Garmin
from pydantic import Field

from ..errors import InvalidRequestError
from ..toolbox import Day, Toolbox

DeletableKind = Literal[
    "activity", "workout", "scheduled_workout", "weigh_in", "blood_pressure", "food_log"
]
_BY_ID: dict[str, Callable[[Garmin, str], Any]] = {
    "activity": lambda api, item: api.delete_activity(item),
    "workout": lambda api, item: api.delete_workout(item),
    "scheduled_workout": lambda api, item: api.unschedule_workout(item),
}
_BY_ID_AND_DATE: dict[str, Callable[[Garmin, str, str], Any]] = {
    "weigh_in": lambda api, item, day: api.delete_weigh_in(item, day),
    "blood_pressure": lambda api, item, day: api.delete_blood_pressure(item, day),
    "food_log": lambda api, item, day: api.delete_food_logs(day, item),
}


def register(toolbox: Toolbox) -> None:
    garmin = toolbox.garmin

    @toolbox.destroy("Delete from Garmin Connect")
    async def delete_item(
        kind: Annotated[DeletableKind, Field(description="What to delete")],
        item_id: Annotated[
            str,
            Field(
                pattern=r"^[A-Za-z0-9-]{1,64}$",
                description="activityId, workoutId, the schedule id from get_calendar, samplePk of "
                "a weigh-in, version of a blood pressure reading, or logId of a food",
            ),
        ],
        date: Annotated[
            Day | None, Field(description="Needed for weigh_in, blood_pressure and food_log")
        ] = None,
    ) -> Any:
        """Permanently delete one item. This cannot be undone: tell the user exactly what will
        be deleted and get their confirmation first."""
        if kind in _BY_ID:
            await garmin.call(lambda api: _BY_ID[kind](api, item_id), write=True)
            return {"deleted": kind, "id": item_id}
        if date is None:
            raise InvalidRequestError(f"Deleting a {kind} needs the date it was recorded on")
        day = (await garmin.day(date)).isoformat()
        await garmin.call(lambda api: _BY_ID_AND_DATE[kind](api, item_id, day), write=True)
        return {"deleted": kind, "id": item_id, "date": day}
