"""Training status and performance metrics."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from garminconnect import Garmin
from pydantic import Field

from ..client import CHUNK_DAYS
from ..errors import InvalidRequestError
from ..shaping import compact, table
from ..toolbox import Day, EndDate, StartDate, Toolbox

MAX_DAYS = 365  # Garmin refuses longer race prediction ranges

Aggregation = Literal["daily", "weekly", "monthly"]
Sport = Literal["running", "cycling", "swimming"]


@dataclass(frozen=True)
class Query:
    start: str
    end: str
    aggregation: str
    sport: str


@dataclass(frozen=True)
class TrainingMetric:
    """How to read one performance metric. The first aggregation is the default."""

    fetch: Callable[[Garmin, Query], Any]
    aggregations: tuple[Aggregation, ...] = ("daily",)
    sports: tuple[Sport, ...] = ()
    chunk_days: int | None = None


TRAINING_METRICS: dict[str, TrainingMetric] = {
    "training_readiness": TrainingMetric(
        lambda api, q: api.get_training_readiness_range(q.start, q.end), chunk_days=CHUNK_DAYS
    ),
    "training_status": TrainingMetric(
        lambda api, q: api.get_weekly_training_status(q.start, q.end), aggregations=("weekly",)
    ),
    "training_load_by_activity": TrainingMetric(
        lambda api, q: api.get_training_load_activities(q.start, q.end)
    ),
    "vo2_max": TrainingMetric(
        lambda api, q: api.get_max_metrics_range(q.start, q.end, aggregation=q.aggregation),
        aggregations=("daily", "weekly", "monthly"),
    ),
    "race_predictions": TrainingMetric(
        lambda api, q: api.get_race_predictions(q.start, q.end, q.aggregation),
        aggregations=("daily", "monthly"),
    ),
    "endurance_score": TrainingMetric(
        lambda api, q: api.get_endurance_score(q.start, q.end, aggregation=q.aggregation),
        aggregations=("weekly", "daily"),
    ),
    "hill_score": TrainingMetric(lambda api, q: api.get_hill_score(q.start, q.end)),
    "fitness_age": TrainingMetric(
        lambda api, q: api.get_fitness_age_daily(q.start, q.end), chunk_days=CHUNK_DAYS
    ),
    "lactate_threshold": TrainingMetric(
        lambda api, q: api.get_lactate_threshold(
            latest=False, start_date=q.start, end_date=q.end, aggregation=q.aggregation
        ),
        aggregations=("daily", "weekly", "monthly"),
    ),
    "functional_threshold_power": TrainingMetric(
        lambda api, q: api.get_functional_threshold_power_range(
            q.start, q.end, sport=q.sport.upper(), aggregation=q.aggregation
        ),
        aggregations=("daily", "weekly", "monthly"),
        sports=("cycling", "running"),
    ),
    "power_to_weight": TrainingMetric(
        lambda api, q: api.get_power_to_weight_range(q.start, q.end, aggregation=q.aggregation),
        aggregations=("daily", "weekly", "monthly"),
    ),
    "power_curve": TrainingMetric(
        lambda api, q: api.get_power_curve(q.start, q.end, sport=q.sport),
        sports=("cycling", "running"),
    ),
    "running_tolerance": TrainingMetric(
        lambda api, q: api.get_running_tolerance(q.start, q.end, aggregation=q.aggregation),
        aggregations=("weekly", "daily"),
    ),
    "running_economy": TrainingMetric(
        lambda api, q: api.get_running_economy_range(q.start, q.end, aggregation=q.aggregation),
        aggregations=("daily", "weekly"),
    ),
    "cycling_ability": TrainingMetric(lambda api, q: api.get_cycling_ability_range(q.start, q.end)),
    "critical_swim_speed": TrainingMetric(
        lambda api, q: api.get_critical_swim_speed_range(q.start, q.end)
    ),
    "heat_altitude_acclimation": TrainingMetric(
        lambda api, q: api.get_heat_altitude_acclimation_range(
            q.start, q.end, aggregation=q.aggregation
        ),
        aggregations=("daily", "weekly", "monthly"),
    ),
    "strength_totals": TrainingMetric(
        lambda api, q: api.get_exercise_stats(q.start, q.end, aggregation=q.aggregation),
        aggregations=("daily", "monthly"),
    ),
    "fastest_splits": TrainingMetric(
        lambda api, q: api.get_fastest_splits(q.start, q.end, activity_type=q.sport),
        sports=("running", "cycling", "swimming"),
    ),
}
TrainingDataType = Literal[
    "training_readiness",
    "training_status",
    "training_load_by_activity",
    "vo2_max",
    "race_predictions",
    "endurance_score",
    "hill_score",
    "fitness_age",
    "lactate_threshold",
    "functional_threshold_power",
    "power_to_weight",
    "power_curve",
    "running_tolerance",
    "running_economy",
    "cycling_ability",
    "critical_swim_speed",
    "heat_altitude_acclimation",
    "strength_totals",
    "fastest_splits",
]


def _choose(kind: str, data_type: str, wanted: str | None, allowed: tuple[str, ...]) -> str:
    """Return the wanted option or the default, explaining what is possible if it is not."""
    if wanted is None:
        return allowed[0] if allowed else ""
    if wanted not in allowed:
        options = " or ".join(allowed) if allowed else "none, leave it out"
        raise InvalidRequestError(f"{kind} for {data_type} can be: {options}")
    return wanted


def register(toolbox: Toolbox) -> None:
    garmin = toolbox.garmin

    @toolbox.read("Training overview")
    async def get_training_overview(date: Day = "today") -> Any:
        """Summarize current fitness: training status and load, load focus, training
        readiness with its causes, VO2 max, and (for today) race time predictions."""
        day = await garmin.day(date)
        today = await garmin.day("today")
        iso = day.isoformat()
        calls: dict[str, Callable[[Garmin], Any]] = {
            "training_status": lambda api: api.get_training_status(iso),
            "training_readiness": lambda api: api.get_training_readiness(iso),
            "vo2_max": lambda api: api.get_max_metrics_latest(iso),
        }
        if day == today:
            calls["race_predictions"] = lambda api: api.get_race_predictions()
        return {"date": iso, **compact(await garmin.gather(calls))}

    @toolbox.read("Training trends")
    async def get_training_data_range(
        data_type: Annotated[TrainingDataType, Field(description="Which metric to return")],
        start_date: StartDate = None,
        end_date: EndDate = None,
        aggregation: Annotated[
            Aggregation | None,
            Field(description="Group by day, week or month. Not every metric supports all three"),
        ] = None,
        sport: Annotated[
            Sport | None,
            Field(
                description="Only for functional_threshold_power, power_curve and fastest_splits"
            ),
        ] = None,
    ) -> Any:
        """Return the history of a performance metric over up to a year. Covers the last 28
        days by default. Many metrics need a compatible watch and stay empty without one.
        Read training_readiness in parts of at most four months.
        Garmin does not say in which unit the weights in strength_totals are; a maxWeight in
        the thousands means grams, and then totalVolume is in grams too."""
        metric = TRAINING_METRICS[data_type]
        chosen_aggregation = _choose("aggregation", data_type, aggregation, metric.aggregations)
        chosen_sport = _choose("sport", data_type, sport, metric.sports)
        first, last = await garmin.date_range(
            start_date, end_date, default_days=28, max_days=MAX_DAYS
        )
        rows = await garmin.series(
            lambda api, start, end: metric.fetch(
                api, Query(start, end, chosen_aggregation, chosen_sport)
            ),
            first,
            last,
            chunk_days=metric.chunk_days,
        )
        rows = [row for row in compact(rows, max_points=100) if row not in ({}, [])]
        result = {
            "data_type": data_type,
            "start_date": first.isoformat(),
            "end_date": last.isoformat(),
            "aggregation": chosen_aggregation,
            "data": (table(rows) if len(rows) > 1 else rows) or "No data in this range",
        }
        if chosen_sport:
            result["sport"] = chosen_sport
        return result
