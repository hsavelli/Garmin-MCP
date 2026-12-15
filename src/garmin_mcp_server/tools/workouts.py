"""Structured workouts: the library, the calendar, training plans and building new ones."""

from collections.abc import Sequence
from datetime import timedelta
from typing import Annotated, Any, Literal, Self

from garminconnect import exercises
from garminconnect.workout import (
    WEIGHT_UNIT_KILOGRAM,
    ConditionType,
    ExecutableStep,
    RepeatGroup,
    SportType,
    StepType,
    TargetType,
    WorkoutSegment,
)
from garminconnect.workout import BaseWorkout as GarminWorkout
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..client import GarminClient
from ..errors import GarminMcpError, InvalidRequestError, NoDataError
from ..shaping import compact, pick
from ..toolbox import Day, EndDate, ItemId, Limit, Offset, StartDate, Toolbox

# Guesses for steps that do not end after a set time, so that the estimated duration of the
# workout, which is all they are used for, is not far too short.
_ASSUMED_STEP_SECONDS = 300
_ASSUMED_SPEED = {"running": 2.8, "cycling": 8.0}  # meters per second
_ASSUMED_REP_SECONDS = 4

WorkoutSport = Literal[
    "running", "cycling", "strength_training", "cardio_training", "hiit", "other"
]
_SPORTS: dict[WorkoutSport, int] = {
    "running": SportType.RUNNING,
    "cycling": SportType.CYCLING,
    "strength_training": SportType.STRENGTH_TRAINING,
    "cardio_training": SportType.CARDIO_TRAINING,
    "hiit": SportType.HIIT,
    "other": SportType.OTHER,
}

StepKind = Literal["warmup", "interval", "recovery", "rest", "cooldown"]
_STEP_TYPES: dict[StepKind, tuple[int, int]] = {  # Garmin's id and display order
    "warmup": (StepType.WARMUP, 1),
    "cooldown": (StepType.COOLDOWN, 2),
    "interval": (StepType.INTERVAL, 3),
    "recovery": (StepType.RECOVERY, 4),
    "rest": (StepType.REST, 5),
}

_ADAPTIVE = "FBT_ADAPTIVE"
_PACE = r"^\d{1,2}:[0-5]\d$"


class _Strict(BaseModel):
    """Refuse unknown fields, so a misspelled one is reported instead of ignored."""

    model_config = ConfigDict(extra="forbid")


_PAIR = Field(min_length=2, max_length=2)
IntPair = Annotated[list[int], _PAIR]
FloatPair = Annotated[list[float], _PAIR]
PacePair = Annotated[list[Annotated[str, Field(pattern=_PACE)]], _PAIR]


class Target(_Strict):
    """The intensity to hold. Set exactly one kind."""

    hr_zone: Annotated[int | None, Field(ge=1, le=5)] = None
    power_zone: Annotated[int | None, Field(ge=1, le=7)] = None
    hr_bpm: Annotated[IntPair | None, Field(description="Lowest and highest beats per minute")] = (
        None
    )
    power_watts: Annotated[IntPair | None, Field(description="Lowest and highest watts")] = None
    cadence: Annotated[
        IntPair | None, Field(description="Lowest and highest steps or revolutions per minute")
    ] = None
    pace_per_km: Annotated[
        PacePair | None,
        Field(description='Fastest and slowest, such as ["4:50", "5:10"]'),
    ] = None
    speed_kmh: Annotated[FloatPair | None, Field(description="Lowest and highest km/h")] = None

    @model_validator(mode="after")
    def _one_kind_in_order(self) -> Self:
        if len(self.model_fields_set) != 1 or None in self.model_dump(exclude_unset=True).values():
            raise ValueError("set exactly one kind of target")
        low, high, _ = self.limits()
        if low is not None and high is not None and not 0 < low <= high:
            raise ValueError("the limits of a target must be positive and in order")
        return self

    def limits(self) -> tuple[float | None, float | None, int | None]:
        """Return Garmin's lower limit, upper limit and zone number."""
        if self.pace_per_km:
            # Garmin stores pace as a speed, so the slowest pace is the lower limit.
            fastest, slowest = (_pace_to_speed(pace) for pace in self.pace_per_km)
            return slowest, fastest, None
        if self.speed_kmh:
            return self.speed_kmh[0] / 3.6, self.speed_kmh[1] / 3.6, None
        for limits in (self.hr_bpm, self.power_watts, self.cadence):
            if limits:
                return limits[0], limits[1], None
        return None, None, self.hr_zone or self.power_zone

    def garmin_type(self) -> tuple[int, str]:
        if self.pace_per_km:
            return TargetType.PACE_ZONE, "pace.zone"
        if self.speed_kmh:
            return TargetType.SPEED_ZONE, "speed.zone"
        if self.cadence:
            return TargetType.CADENCE, "cadence"
        if self.power_watts or self.power_zone:
            return TargetType.POWER_ZONE, "power.zone"
        return TargetType.HEART_RATE_ZONE, "heart.rate.zone"


class Step(_Strict):
    """One step. It ends after seconds, meters or reps, or when lap is pressed if none is set."""

    kind: StepKind
    seconds: Annotated[int | None, Field(ge=1, le=86400)] = None
    meters: Annotated[int | None, Field(ge=1, le=1_000_000)] = None
    reps: Annotated[int | None, Field(ge=1, le=1000)] = None
    target: Target | None = None
    exercise: Annotated[
        str | None,
        Field(max_length=80, description="Strength only: a name from find_exercises"),
    ] = None
    weight_kg: Annotated[float | None, Field(gt=0, le=1000, description="Strength only")] = None
    note: Annotated[str | None, Field(max_length=512)] = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if sum(value is not None for value in (self.seconds, self.meters, self.reps)) > 1:
            raise ValueError("a step ends by seconds, meters or reps, not several of them")
        if self.weight_kg is not None and self.exercise is None:
            raise ValueError("weight_kg needs an exercise")
        return self


class Repeat(_Strict):
    """Steps done several times."""

    repeat: Annotated[int, Field(ge=1, le=99, description="How many times")]
    steps: Annotated[list[Step], Field(min_length=1, max_length=20)]
    skip_last_rest: Annotated[
        bool, Field(description="Leave out the recovery after the last round")
    ] = False


Steps = Annotated[
    list[Step | Repeat],
    Field(
        min_length=1,
        max_length=50,
        description='In order. For example 10 min easy, then 5 x 1 km: [{"kind":"warmup",'
        '"seconds":600},{"repeat":5,"steps":[{"kind":"interval","meters":1000,"target":'
        '{"pace_per_km":["4:20","4:30"]}},{"kind":"recovery","seconds":90}]},'
        '{"kind":"cooldown"}]',
    ),
]
WorkoutName = Annotated[str, Field(min_length=1, max_length=80)]
WorkoutNotes = Annotated[str | None, Field(max_length=1024)]


def _pace_to_speed(pace: str) -> float:
    minutes, seconds = pace.split(":")
    total = int(minutes) * 60 + int(seconds)
    return 1000 / total if total else 0.0


def build_workout(
    name: str, sport: WorkoutSport, steps: Sequence[Step | Repeat], notes: str | None
) -> dict[str, Any]:
    """Translate the simple step list into Garmin's workout format."""
    sport_type = {"sportTypeId": _SPORTS[sport], "sportTypeKey": sport}
    order = 0
    built: list[ExecutableStep | RepeatGroup] = []
    total = 0.0

    def next_order() -> int:
        nonlocal order
        order += 1
        return order

    for step in steps:
        if isinstance(step, Step):
            built.append(_build_step(step, sport, next_order()))
            total += _estimated_seconds(step, sport)
            continue
        # A group comes before the steps inside it.
        group_order = next_order()
        inner = [_build_step(child, sport, next_order()) for child in step.steps]
        built.append(_build_repeat(step, group_order, inner))
        total += step.repeat * sum(_estimated_seconds(child, sport) for child in step.steps)

    return GarminWorkout(
        workoutName=name,
        description=notes,
        sportType=sport_type,
        estimatedDurationInSecs=round(total),
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=sport_type, workoutSteps=built)],
    ).to_dict()


def _build_repeat(
    step: Repeat, order: int, inner: list[ExecutableStep | RepeatGroup] | list[ExecutableStep]
) -> RepeatGroup:
    return RepeatGroup(
        stepOrder=order,
        stepType={"stepTypeId": StepType.REPEAT, "stepTypeKey": "repeat", "displayOrder": 6},
        numberOfIterations=step.repeat,
        workoutSteps=list(inner),
        endCondition=_condition(ConditionType.ITERATIONS, "iterations", displayable=False),
        endConditionValue=float(step.repeat),
        skipLastRestStep=step.skip_last_rest,
    )


def _build_step(step: Step, sport: WorkoutSport, order: int) -> ExecutableStep:
    type_id, type_order = _STEP_TYPES[step.kind]
    if step.seconds is not None:
        condition, value = _condition(ConditionType.TIME, "time"), float(step.seconds)
    elif step.meters is not None:
        condition, value = _condition(ConditionType.DISTANCE, "distance"), float(step.meters)
    elif step.reps is not None:
        condition, value = _condition(ConditionType.REPS, "reps"), float(step.reps)
    else:
        condition, value = _condition(ConditionType.LAP_BUTTON, "lap.button"), None

    target_id, target_key = (
        step.target.garmin_type() if step.target else (TargetType.NO_TARGET, "no.target")
    )
    low, high, zone = step.target.limits() if step.target else (None, None, None)
    return ExecutableStep(
        stepOrder=order,
        stepType={"stepTypeId": type_id, "stepTypeKey": step.kind, "displayOrder": type_order},
        endCondition=condition,
        endConditionValue=value,
        targetType={
            "workoutTargetTypeId": target_id,
            "workoutTargetTypeKey": target_key,
            "displayOrder": 1,
        },
        targetValueOne=low,
        targetValueTwo=high,
        zoneNumber=zone,
        description=step.note,
        **_exercise_fields(step, sport),
    )


def _condition(type_id: int, key: str, *, displayable: bool = True) -> dict[str, Any]:
    return {
        "conditionTypeId": type_id,
        "conditionTypeKey": key,
        "displayOrder": type_id,
        "displayable": displayable,
    }


def _exercise_fields(step: Step, sport: WorkoutSport) -> dict[str, Any]:
    if step.exercise is None:
        return {}
    if sport not in ("strength_training", "cardio_training", "hiit"):
        raise InvalidRequestError(f"A {sport} workout cannot have exercises")
    found = exercises.resolve(step.exercise)
    if found is None:
        # Garmin stores an unknown exercise as an empty name without complaining.
        close = [item["name"] for item in exercises.find(step.exercise)[:5]]
        hint = f" Did you mean: {', '.join(close)}?" if close else " Look it up in find_exercises."
        raise InvalidRequestError(f"Garmin has no exercise named {step.exercise!r}.{hint}")
    fields: dict[str, Any] = {"category": found["category"], "exerciseName": found["exercise"]}
    if step.weight_kg is not None:
        fields |= {"weightValue": step.weight_kg, "weightUnit": dict(WEIGHT_UNIT_KILOGRAM)}
    return fields


def _estimated_seconds(step: Step, sport: WorkoutSport) -> float:
    if step.seconds is not None:
        return step.seconds
    if step.reps is not None:
        return step.reps * _ASSUMED_REP_SECONDS
    if step.meters is None:
        return _ASSUMED_STEP_SECONDS
    speed = _ASSUMED_SPEED.get(sport, 2.8)
    if step.target and (step.target.pace_per_km or step.target.speed_kmh):
        low, high, _ = step.target.limits()
        speed = ((low or speed) + (high or speed)) / 2
    return step.meters / speed


def _summarize(workout: dict[str, Any]) -> dict[str, Any]:
    minutes = round((workout.get("estimatedDurationInSecs") or 0) / 60)
    return {
        **pick(workout, ("workoutId", "workoutName", "description", "createdDate", "updateDate")),
        "sport": (workout.get("sportType") or {}).get("sportTypeKey"),
        **({"estimated_minutes": minutes} if minutes else {}),
    }


def _without_workout(schedule: Any) -> Any:
    """Leave out the copy of the whole workout inside a calendar entry."""
    if not isinstance(schedule, dict):
        return schedule
    return {name: value for name, value in schedule.items() if name != "workout"}


def _catalog_key(value: str, kind: str, known: list[str]) -> str:
    key = value.strip().upper().replace(" ", "_")
    if key not in known:
        raise InvalidRequestError(f"Unknown {kind} {value!r}. Known: {', '.join(known)}")
    return key


def _muscles() -> list[str]:
    return sorted({muscle for item in exercises.EXERCISES for muscle in item["primary_muscles"]})


def _sport_key(name: str) -> str:
    key = name.strip().lower().replace(" ", "_")
    return {"strength": "strength_training", "cardio": "cardio_training"}.get(key, key)


async def _last_synced_device(garmin: GarminClient) -> int:
    try:
        found = await garmin.call(lambda api: api.get_device_last_used())
    except NoDataError:
        found = None
    device = found.get("userDeviceId") if isinstance(found, dict) else None
    if not device:
        raise InvalidRequestError(
            "Garmin does not say which device synced last. Choose one from get_devices and give "
            "its device_id."
        )
    return int(device)


def register(toolbox: Toolbox) -> None:
    garmin = toolbox.garmin

    @toolbox.read("Workout library")
    async def get_workouts(
        sport: Annotated[
            str | None, Field(max_length=40, description="For example running or cycling")
        ] = None,
        limit: Limit = 20,
        offset: Offset = 0,
    ) -> Any:
        """List saved workouts. These are plans, not recorded activities."""
        found = await garmin.call(
            lambda api: api.get_workouts(
                offset, limit, sport_type_keys=[_sport_key(sport)] if sport else None
            )
        )
        found = found or []
        return {
            "next_offset": offset + limit if len(found) == limit else None,
            "workouts": [_summarize(workout) for workout in found],
        }

    @toolbox.read("Workout steps")
    async def get_workout(
        workout_id: Annotated[ItemId, Field(description="The id from get_workouts")],
    ) -> Any:
        """Return one saved workout with all its steps."""
        return compact(await garmin.call(lambda api: api.get_workout_by_id(workout_id)))

    @toolbox.read("Find exercises")
    async def find_exercises(
        search: Annotated[
            str | None, Field(min_length=2, max_length=60, description="Part of the name")
        ] = None,
        muscle: Annotated[
            str | None, Field(max_length=40, description="For example CHEST, GLUTES or ABS")
        ] = None,
        equipment: Annotated[
            str | None, Field(max_length=40, description="For example DUMBBELL or KETTLEBELL")
        ] = None,
        limit: Limit = 30,
    ) -> Any:
        """Look up exercise names for strength workouts in Garmin's catalog."""
        if not (search or muscle or equipment):
            raise InvalidRequestError("Give a search text, a muscle or equipment")
        found = exercises.find(search) if search else list(exercises.EXERCISES)
        if muscle:
            key = _catalog_key(muscle, "muscle", _muscles())
            found = [item for item in found if key in item["primary_muscles"]]
        if equipment:
            key = _catalog_key(equipment, "equipment", sorted(exercises.EQUIPMENT_NAMES))
            found = [item for item in found if key in item["equipment"]]
        return {
            "total": len(found),
            "exercises": [
                pick(item, ("name", "primary_muscles", "equipment")) for item in found[:limit]
            ],
        }

    @toolbox.read("Training calendar")
    async def get_calendar(start_date: StartDate = None, end_date: EndDate = None) -> Any:
        """Return workouts scheduled in a period, including those from Garmin Coach plans, and
        races. Covers the next 14 days by default."""
        first = await garmin.day(start_date or "today")
        if end_date:
            _, last = await garmin.date_range(
                first.isoformat(), end_date, default_days=14, max_days=190
            )
        else:
            last = first + timedelta(days=13)
        start, end = first.isoformat(), last.isoformat()
        found = await garmin.gather(
            {
                "workouts": lambda api: api.get_scheduled_workouts_by_period(start, end),
                "events": lambda api: api.get_calendar_events(start, end),
            }
        )
        return {"start_date": start, "end_date": end, **compact(found)}

    @toolbox.read("Training plans")
    async def get_training_plans(
        plan_id: Annotated[
            ItemId | None, Field(description="Give one to get the plan in detail")
        ] = None,
    ) -> Any:
        """List training plans, including Garmin Coach, or return one in detail."""
        plans = await garmin.call(lambda api: api.get_training_plans(limit=100)) or {}
        if plan_id is None:
            return compact(plans) or "No training plans"
        plan: dict[str, Any] = next(
            (
                item
                for item in plans.get("trainingPlanList") or []
                if str(item.get("trainingPlanId")) == str(plan_id)
            ),
            {},
        )
        # Garmin Coach plans that adapt to the user live at another address.
        if plan.get("trainingPlanCategory") == _ADAPTIVE:
            detail = await garmin.call(lambda api: api.get_adaptive_training_plan_by_id(plan_id))
        else:
            detail = await garmin.call(lambda api: api.get_training_plan_by_id(plan_id))
        return compact(detail)

    @toolbox.write("Create workout")
    async def create_workout(
        name: WorkoutName,
        sport: WorkoutSport,
        steps: Steps,
        notes: WorkoutNotes = None,
        schedule_on: Annotated[
            Day | None, Field(description="Also put it on the calendar for this day")
        ] = None,
    ) -> Any:
        """Save a structured workout to the user's Garmin library, and optionally schedule it.
        Scheduled workouts reach the watch at its next sync."""
        payload = build_workout(name, sport, steps, notes)
        day = (await garmin.day(schedule_on)).isoformat() if schedule_on else None
        created = await garmin.call(lambda api: api.upload_workout(payload), write=True)
        workout_id = (created or {}).get("workoutId")
        result = {"workoutId": workout_id, "name": name, "steps": len(steps)}
        if day is None:
            return result
        if workout_id is None:
            return {**result, "not_scheduled": "Garmin did not return the id of the new workout"}
        # The workout exists by now, so a failure here must not look like nothing happened.
        try:
            await garmin.call(lambda api: api.schedule_workout(workout_id, day), write=True)
        except GarminMcpError as exc:
            problem = f"{exc} The workout itself was saved, so do not create it again."
            return {**result, "not_scheduled": problem}
        return {**result, "scheduled_on": day}

    @toolbox.write("Schedule workout")
    async def schedule_workout(
        workout_id: Annotated[ItemId, Field(description="The id from get_workouts")],
        date: Day,
    ) -> Any:
        """Put a saved workout on the calendar. It reaches the watch at its next sync."""
        day = (await garmin.day(date)).isoformat()
        found = await garmin.call(lambda api: api.schedule_workout(workout_id, day), write=True)
        return {
            "workoutId": workout_id,
            "date": day,
            "scheduled": compact(_without_workout(found)),
        }

    @toolbox.write("Move scheduled workout", repeatable=True)
    async def reschedule_workout(
        schedule_id: Annotated[
            ItemId, Field(description="The schedule id from get_calendar, not the workoutId")
        ],
        date: Day,
    ) -> Any:
        """Move a workout that is on the calendar to another day."""
        day = (await garmin.day(date)).isoformat()
        await garmin.call(lambda api: api.reschedule_workout(schedule_id, day), write=True)
        return {"rescheduled": schedule_id, "date": day}

    @toolbox.write("Send workout to watch", repeatable=True)
    async def send_workout_to_device(
        workout_id: Annotated[ItemId, Field(description="The id from get_workouts")],
        device_id: Annotated[
            ItemId | None,
            Field(description="The deviceId from get_devices. Defaults to the last synced one"),
        ] = None,
    ) -> Any:
        """Queue a saved workout for a watch without scheduling it."""
        device = device_id or await _last_synced_device(garmin)
        await garmin.call(lambda api: api.push_workout_to_device(workout_id, device), write=True)
        return {"queued": workout_id, "deviceId": device, "note": "It arrives at the next sync"}

    @toolbox.destroy("Replace workout")
    async def replace_workout(
        workout_id: Annotated[ItemId, Field(description="The id from get_workouts")],
        name: WorkoutName,
        sport: WorkoutSport,
        steps: Steps,
        notes: WorkoutNotes = None,
    ) -> Any:
        """Overwrite a saved workout, keeping its id and its place on the calendar. The old
        steps are lost, so confirm with the user first."""
        payload = build_workout(name, sport, steps, notes)
        await garmin.call(lambda api: api.update_workout(workout_id, payload), write=True)
        return {"replaced": workout_id, "name": name, "steps": len(steps)}
