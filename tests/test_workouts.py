"""Building, saving and scheduling workouts."""

from typing import Any

import pytest
from garminconnect.workout import (
    PaceTarget,
    create_cooldown_step,
    create_recovery_step,
    create_repeat_group,
    create_strength_set,
    create_targeted_distance_interval_step,
    create_warmup_step,
    pace_to_mps,
)

from garmin_mcp_server.config import Access
from garmin_mcp_server.tools.workouts import Repeat, Step, Target, build_workout

from .conftest import Assistant, Connect, FakeGarmin, Reply, ToolFailed

UPLOAD = "/workout-service/workout"
SCHEDULE = "/workout-service/schedule"
EASY = [{"kind": "warmup", "seconds": 600}]


def steps_of(workout: dict[str, Any]) -> list[dict[str, Any]]:
    (segment,) = workout["workoutSegments"]
    steps: list[dict[str, Any]] = segment["workoutSteps"]
    return steps


def test_intervals_match_what_the_library_builds() -> None:
    """Upstream verified its helpers against Garmin, so they are the reference."""
    built = build_workout(
        "5 x 1 km",
        "running",
        [
            Step(kind="warmup", seconds=600),
            Repeat(
                repeat=5,
                steps=[
                    Step(kind="interval", meters=1000, target=Target(pace_per_km=["4:20", "4:30"])),
                    Step(kind="recovery", seconds=90),
                ],
            ),
            Step(kind="cooldown", seconds=300),
        ],
        None,
    )
    reference = [
        create_warmup_step(600, 1),
        create_repeat_group(
            5,
            [
                create_targeted_distance_interval_step(
                    1000,
                    3,
                    PaceTarget(
                        lower_limit=pace_to_mps(4, 30, "km"), upper_limit=pace_to_mps(4, 20, "km")
                    ),
                ),
                create_recovery_step(90, 4),
            ],
            2,
            skip_last_rest_step=False,
        ),
        create_cooldown_step(300, 5),
    ]
    assert steps_of(built) == [step.model_dump(exclude_none=True) for step in reference]
    # 600 + 5 x (265 + 90) + 300
    assert built["estimatedDurationInSecs"] == 2675


def test_strength_sets_match_what_the_library_builds() -> None:
    built = build_workout(
        "Push",
        "strength_training",
        [
            Repeat(
                repeat=4,
                steps=[
                    Step(kind="interval", reps=8, exercise="Barbell Bench Press", weight_kg=60),
                    Step(kind="rest", seconds=120),
                ],
            )
        ],
        "Keep elbows in",
    )
    reference = create_strength_set(
        "BENCH_PRESS", 1, 4, 8, 120, exercise_name="BARBELL_BENCH_PRESS", weight_kg=60
    )
    (block,) = steps_of(built)
    assert block.pop("skipLastRestStep") is False
    assert block == reference.model_dump(exclude_none=True)
    assert built["description"] == "Keep elbows in"
    assert built["sportType"] == {"sportTypeId": 5, "sportTypeKey": "strength_training"}


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ({"hr_zone": 2}, (4, "heart.rate.zone", None, None, 2)),
        ({"hr_bpm": [140, 150]}, (4, "heart.rate.zone", 140, 150, None)),
        ({"power_zone": 4}, (2, "power.zone", None, None, 4)),
        ({"power_watts": [240, 260]}, (2, "power.zone", 240, 260, None)),
        ({"cadence": [85, 95]}, (3, "cadence", 85, 95, None)),
        ({"speed_kmh": [36, 36]}, (5, "speed.zone", 10, 10, None)),
        ({"pace_per_km": ["3:20", "4:10"]}, (6, "pace.zone", 4, 5, None)),
    ],
)
def test_targets(target: dict[str, Any], expected: tuple[Any, ...]) -> None:
    step = Step(kind="interval", seconds=60, target=Target(**target))
    (built,) = steps_of(build_workout("w", "cycling", [step], None))
    assert (
        built["targetType"]["workoutTargetTypeId"],
        built["targetType"]["workoutTargetTypeKey"],
        built.get("targetValueOne"),
        built.get("targetValueTwo"),
        built.get("zoneNumber"),
    ) == expected


def test_step_without_a_length_ends_with_the_lap_button() -> None:
    (built,) = steps_of(build_workout("w", "running", [Step(kind="cooldown")], None))
    assert built["endCondition"]["conditionTypeId"] == 1
    assert "endConditionValue" not in built


@pytest.mark.parametrize(
    ("step", "message"),
    [
        ({"kind": "interval", "seconds": 60, "meters": 400}, "not several of them"),
        ({"kind": "interval", "target": {}}, "exactly one kind of target"),
        ({"kind": "interval", "target": {"hr_zone": 2, "power_zone": 2}}, "exactly one kind"),
        ({"kind": "interval", "target": {"pace_per_km": ["5:10", "4:50"]}}, "in order"),
        ({"kind": "interval", "target": {"hr_bpm": [160, 150]}}, "in order"),
        ({"kind": "interval", "duration": 60}, "duration"),
        ({"kind": "interval", "weight_kg": 20}, "needs an exercise"),
        ({"kind": "interval", "exercise": "Bench Press"}, "running workout cannot have exercises"),
    ],
)
def test_bad_steps_are_explained_and_not_sent(
    assistant: Assistant, fake: FakeGarmin, step: dict[str, Any], message: str
) -> None:
    with pytest.raises(ToolFailed, match=message):
        assistant.call("create_workout", name="w", sport="running", steps=[step])
    assert fake.changes() == []


def test_unknown_exercise_is_refused(assistant: Assistant) -> None:
    """Garmin would silently save it without a name."""
    step = {"kind": "interval", "reps": 5, "exercise": "bench press"}
    with pytest.raises(ToolFailed, match=r"Did you mean: .*Barbell Bench Press"):
        assistant.call("create_workout", name="w", sport="strength_training", steps=[step])


def test_create_and_schedule(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("POST", UPLOAD, {"workoutId": 55})
    fake.on("POST", f"{SCHEDULE}/55", {"workoutScheduleId": 8})

    found = assistant.call(
        "create_workout", name="Easy", sport="running", steps=EASY, schedule_on="2026-03-12"
    )

    assert found == {"workoutId": 55, "name": "Easy", "steps": 1, "scheduled_on": "2026-03-12"}
    upload, schedule = fake.changes()
    assert upload.body["workoutName"] == "Easy"
    assert schedule.body == {"date": "2026-03-12"}


def test_failed_scheduling_does_not_hide_the_new_workout(
    assistant: Assistant, fake: FakeGarmin
) -> None:
    fake.on("POST", UPLOAD, {"workoutId": 55})
    fake.on("POST", f"{SCHEDULE}/55", Reply(400, {"message": "Date is in the past"}))

    found = assistant.call(
        "create_workout", name="Easy", sport="running", steps=EASY, schedule_on="2020-01-01"
    )

    assert found["workoutId"] == 55
    assert "Date is in the past" in found["not_scheduled"]
    assert "do not create it again" in found["not_scheduled"]


def test_a_bad_date_is_noticed_before_anything_is_saved(
    assistant: Assistant, fake: FakeGarmin
) -> None:
    with pytest.raises(ToolFailed, match="not a real date"):
        assistant.call(
            "create_workout", name="Easy", sport="running", steps=EASY, schedule_on="2026-02-30"
        )
    assert fake.changes() == []


def test_reschedule_keeps_the_calendar_entry(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("GET", f"{SCHEDULE}/8", {"workoutScheduleId": 8, "workout": {"workoutId": 55, "x": 1}})
    fake.on("PUT", f"{SCHEDULE}/8", {})

    assistant.call("reschedule_workout", schedule_id=8, date="2026-03-14")

    (request,) = fake.changes()
    assert request.body == {
        "workoutScheduleId": 8,
        "calendarDate": "2026-03-14",
        "workout": {"workoutId": 55},
    }


def test_send_to_the_last_used_watch(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("GET", "/device-service/deviceservice/mylastused", {"userDeviceId": 3})
    fake.on("GET", f"{UPLOAD}/55", {"workoutId": 55, "workoutName": "Easy"})
    fake.on("POST", "/device-service/devicemessage/messages", [])

    assistant.call("send_workout_to_device", workout_id=55)

    (request,) = fake.changes()
    assert (request.body[0]["deviceId"], request.body[0]["metaDataId"]) == (3, 55)


def test_calendar_covers_the_coming_two_weeks(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("GET", f"{SCHEDULE}/workoutScheduleByPeriod", [{"workoutScheduleId": 8}])
    fake.on("GET", "/calendar-service/events", [{"title": "Race"}])

    found = assistant.call("get_calendar")

    assert found == {
        "start_date": "2026-03-10",
        "end_date": "2026-03-23",
        "workouts": [{"workoutScheduleId": 8}],
        "events": [{"title": "Race"}],
    }


def test_garmin_coach_plans_use_their_own_address(assistant: Assistant, fake: FakeGarmin) -> None:
    plans = "/trainingplan-service/trainingplan"
    fake.on(
        "GET",
        f"{plans}/plans",
        {
            "trainingPlanList": [
                {"trainingPlanId": 1, "trainingPlanCategory": "FBT_ADAPTIVE"},
                {"trainingPlanId": 2, "trainingPlanCategory": "PACE"},
            ]
        },
    )
    fake.on("GET", f"{plans}/fbt-adaptive/1", {"name": "Coach"})
    fake.on("GET", f"{plans}/phased/2", {"name": "Classic"})

    assert assistant.call("get_training_plans", plan_id=1) == {"name": "Coach"}
    assert assistant.call("get_training_plans", plan_id=2) == {"name": "Classic"}


def test_replacing_needs_full_access(connect: Connect, fake: FakeGarmin) -> None:
    arguments: dict[str, Any] = {"workout_id": 55, "name": "New", "sport": "other", "steps": EASY}
    with pytest.raises(Exception, match="replace_workout"):
        connect(Access.WRITE).call("replace_workout", **arguments)

    fake.on("PUT", f"{UPLOAD}/55", {})
    connect(Access.FULL).call("replace_workout", **arguments)
    (request,) = fake.changes()
    assert (request.body["workoutId"], request.body["workoutName"]) == (55, "New")


def test_find_exercises_by_muscle_and_equipment(assistant: Assistant) -> None:
    found = assistant.call("find_exercises", muscle="chest", equipment="dumbbell", limit=5)
    assert found["total"] > 5
    assert len(found["exercises"]) == 5
    assert all("CHEST" in item["primary_muscles"] for item in found["exercises"])
    with pytest.raises(ToolFailed, match=r"Unknown muscle 'wings'.*CHEST"):
        assistant.call("find_exercises", muscle="wings")


def test_sending_needs_a_device_if_none_has_synced(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("GET", f"{UPLOAD}/55", {"workoutId": 55, "workoutName": "Easy"})
    with pytest.raises(ToolFailed, match="give its device_id"):
        assistant.call("send_workout_to_device", workout_id=55)
    assert fake.changes() == []


def test_library_accepts_everyday_sport_names(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("GET", "/workout-service/workouts", [])
    assistant.call("get_workouts", sport="Strength")
    (request,) = fake.asked("/workout-service/workouts")
    assert request.param("sportTypeKey") == "strength_training"
