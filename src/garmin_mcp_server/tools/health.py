"""Daily health: the overview of a day, one day in depth, and trends over a range."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from garminconnect import Garmin
from pydantic import Field

from ..client import CHUNK_DAYS
from ..shaping import compact, grams_to_kg, table
from ..toolbox import Day, EndDate, StartDate, Toolbox

MAX_DAYS = 366

_SUMMARY_FIELDS = (
    "calendarDate",
    "totalSteps",
    "dailyStepGoal",
    "totalDistanceMeters",
    "totalKilocalories",
    "activeKilocalories",
    "bmrKilocalories",
    "floorsAscended",
    "moderateIntensityMinutes",
    "vigorousIntensityMinutes",
    "restingHeartRate",
    "minHeartRate",
    "maxHeartRate",
    "averageStressLevel",
    "maxStressLevel",
    "bodyBatteryHighestValue",
    "bodyBatteryLowestValue",
    "bodyBatteryChargedValue",
    "bodyBatteryDrainedValue",
    "sleepingSeconds",
    "sedentarySeconds",
    "activeSeconds",
    "highlyActiveSeconds",
)


def _is_spo2(name: str) -> bool:
    return name == "calendarDate" or "spo2" in name.lower()


def _is_basic(name: str) -> bool:
    return name in _SUMMARY_FIELDS or _is_spo2(name) or "respiration" in name.lower()


@dataclass(frozen=True)
class RangeMetric:
    """How to read one kind of health data over a range of days."""

    fetch: Callable[[Garmin, str, str], Any]
    key: str | None = None
    keep: Callable[[str], bool] | None = None
    chunk_days: int | None = CHUNK_DAYS


RANGE_METRICS: dict[str, RangeMetric] = {
    "daily_summary": RangeMetric(
        lambda api, start, end: api.get_daily_summaries(start, end),
        key="data",
        keep=_is_basic,
    ),
    "steps": RangeMetric(lambda api, start, end: api.get_daily_steps(start, end)),
    "floors": RangeMetric(lambda api, start, end: api.get_daily_floors_stats(start, end)),
    "calories": RangeMetric(
        lambda api, start, end: api.get_calories_daily(start, end), chunk_days=None
    ),
    "intensity_minutes": RangeMetric(
        lambda api, start, end: api.get_daily_intensity_minutes_stats(start, end)
    ),
    "heart_rate": RangeMetric(lambda api, start, end: api.get_daily_heart_rate_stats(start, end)),
    "resting_heart_rate": RangeMetric(
        lambda api, start, end: api.get_rhr_daily(start, end), chunk_days=None
    ),
    "hrv": RangeMetric(
        lambda api, start, end: api.get_hrv_data_range(start, end), key="hrvSummaries"
    ),
    "sleep": RangeMetric(lambda api, start, end: api.get_sleep_daily(start, end)),
    "sleep_score": RangeMetric(
        lambda api, start, end: api.get_sleep_scores_daily(start, end), chunk_days=None
    ),
    "stress": RangeMetric(lambda api, start, end: api.get_daily_stress_stats(start, end)),
    "body_battery": RangeMetric(
        lambda api, start, end: api.get_daily_body_battery_stats(start, end)
    ),
    "respiration": RangeMetric(lambda api, start, end: api.get_daily_respiration_stats(start, end)),
    "spo2": RangeMetric(
        lambda api, start, end: api.get_daily_summaries(start, end), key="data", keep=_is_spo2
    ),
    "hydration": RangeMetric(lambda api, start, end: api.get_daily_hydration_stats(start, end)),
    "body_composition": RangeMetric(
        lambda api, start, end: api.get_body_composition(start, end), key="dateWeightList"
    ),
    "blood_pressure": RangeMetric(
        lambda api, start, end: api.get_blood_pressure(start, end), key="measurementSummaries"
    ),
    "health_status": RangeMetric(lambda api, start, end: api.get_health_status_range(start, end)),
    "health_snapshots": RangeMetric(
        lambda api, start, end: api.get_health_snapshots_range(start, end)
    ),
    "ecg": RangeMetric(lambda api, start, end: api.get_ecg_daily(start, end), key="content"),
    "glucose": RangeMetric(
        lambda api, start, end: api.get_glucose_data_range(start, end), key="glucoseList"
    ),
}
HealthDataType = Literal[
    "daily_summary",
    "steps",
    "floors",
    "calories",
    "intensity_minutes",
    "heart_rate",
    "resting_heart_rate",
    "hrv",
    "sleep",
    "sleep_score",
    "stress",
    "body_battery",
    "respiration",
    "spo2",
    "hydration",
    "body_composition",
    "blood_pressure",
    "health_status",
    "health_snapshots",
    "ecg",
    "glucose",
]

DAY_METRICS: dict[str, Callable[[Garmin, str], Any]] = {
    "sleep": lambda api, day: api.get_sleep_data(day),
    "naps": lambda api, day: api.get_naps(day),
    "heart_rate": lambda api, day: api.get_heart_rates(day),
    "hrv": lambda api, day: api.get_hrv_data(day),
    "stress_and_body_battery": lambda api, day: api.get_stress_data(day),
    "body_battery_events": lambda api, day: api.get_body_battery_events(day),
    "respiration": lambda api, day: api.get_respiration_data(day),
    "spo2": lambda api, day: api.get_spo2_data(day),
    "steps": lambda api, day: api.get_steps_data(day),
    "floors": lambda api, day: api.get_floors(day),
    "intensity_minutes": lambda api, day: api.get_intensity_minutes_data(day),
    "hydration": lambda api, day: api.get_hydration_all_data(day),
    "health_status": lambda api, day: api.get_health_status(day),
    "events": lambda api, day: api.get_all_day_events(day),
    "jet_lag": lambda api, day: api.get_jetlag_status(day),
}
DayDataType = Literal[
    "sleep",
    "naps",
    "heart_rate",
    "hrv",
    "stress_and_body_battery",
    "body_battery_events",
    "respiration",
    "spo2",
    "steps",
    "floors",
    "intensity_minutes",
    "hydration",
    "health_status",
    "events",
    "jet_lag",
]


def register(toolbox: Toolbox) -> None:
    garmin = toolbox.garmin

    @toolbox.read("Daily overview")
    async def get_daily_overview(date: Day = "today") -> Any:
        """Summarize one day: activity, heart rate, stress, Body Battery, sleep, HRV and
        training readiness. Start here for questions like "how am I doing today?"."""
        day = (await garmin.day(date)).isoformat()
        found = await garmin.gather(
            {
                "summary": lambda api: api.get_stats(day),
                "sleep": lambda api: api.get_sleep_data(day),
                "hrv": lambda api: api.get_hrv_data(day),
                "training_readiness": lambda api: api.get_training_readiness(day),
            }
        )
        # The full sleep record repeats itself around this object; the rest is samples.
        if isinstance(found["sleep"], dict) and "dailySleepDTO" in found["sleep"]:
            found["sleep"] = found["sleep"]["dailySleepDTO"]
        if isinstance(found["hrv"], dict) and "hrvSummary" in found["hrv"]:
            found["hrv"] = found["hrv"]["hrvSummary"]
        return {"date": day, **compact(found)}

    @toolbox.read("One day in detail")
    async def get_day_details(
        data_type: Annotated[DayDataType, Field(description="Which data to return")],
        date: Day = "today",
        max_points: Annotated[
            int,
            Field(
                ge=0,
                le=500,
                description="Points to keep of each intraday series, evenly spaced. 0 omits them",
            ),
        ] = 48,
    ) -> Any:
        """Return one kind of health data for a single day, including how it changed during
        the day. Sleep is filed under the date the user woke up."""
        day = (await garmin.day(date)).isoformat()
        data = await garmin.call(lambda api: DAY_METRICS[data_type](api, day))
        return {
            "date": day,
            "data_type": data_type,
            "data": compact(data, max_points=max_points) or "No data recorded for this day",
        }

    @toolbox.read("Health trends")
    async def get_health_data_range(
        data_type: Annotated[HealthDataType, Field(description="Which data to return")],
        start_date: StartDate = None,
        end_date: EndDate = None,
    ) -> Any:
        """Return one value (or a few) per day over up to a year, as a table. Covers the last 7
        days by default. Use daily_summary for several basics at once. Days without data are
        missing from the result."""
        first, last = await garmin.date_range(
            start_date, end_date, default_days=7, max_days=MAX_DAYS
        )
        metric = RANGE_METRICS[data_type]
        rows = await garmin.series(
            metric.fetch, first, last, key=metric.key, chunk_days=metric.chunk_days
        )
        if metric.keep is not None:
            rows = [{name: row[name] for name in row if metric.keep(name)} for row in rows]
        if data_type == "body_composition":
            rows = [grams_to_kg(row) for row in rows]
        rows = [row for row in compact(rows) if row not in ({}, [])]
        return {
            "data_type": data_type,
            "start_date": first.isoformat(),
            "end_date": last.isoformat(),
            "count": len(rows),
            "data": table(rows) or "No data in this range",
        }

    @toolbox.read("Menstrual cycle and pregnancy")
    async def get_womens_health(date: Day = "today") -> Any:
        """Return menstrual cycle tracking for a day, and pregnancy tracking if it is in use.
        Only call this when the user asks about it."""
        day = (await garmin.day(date)).isoformat()
        found = await garmin.gather(
            {
                "day": lambda api: api.get_menstrual_data_for_date(day),
                "cycle": lambda api: api.get_menstrual_cycle_summary(day),
                "pregnancy": lambda api: api.get_pregnancy_summary(),
            }
        )
        return {"date": day, **compact(found)}
