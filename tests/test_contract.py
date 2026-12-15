"""Every tool and every data type must fit the installed ``garminconnect`` version.

Garmin answers everything with an empty result here. A library method that was renamed or takes
other arguments raises a TypeError or AttributeError, which tools report as unexpected.
"""

from typing import Any, get_args

import pytest

from garmin_mcp_server.resources import VIEWS
from garmin_mcp_server.tools.account import _ACHIEVEMENTS, AchievementKind
from garmin_mcp_server.tools.activities import SECTIONS, Section
from garmin_mcp_server.tools.deletion import DeletableKind
from garmin_mcp_server.tools.health import (
    DAY_METRICS,
    RANGE_METRICS,
    DayDataType,
    HealthDataType,
)
from garmin_mcp_server.tools.training import TRAINING_METRICS, TrainingDataType

from .conftest import Assistant, Connect, FakeGarmin, Reply, ToolFailed

GEAR = "0123456789abcdef0123456789abcdef"
MEALS = {"meals": [{"mealId": 1, "mealName": "BREAKFAST"}]}
STEPS = [{"kind": "warmup", "seconds": 600}]

CALLS: list[tuple[str, dict[str, Any]]] = [
    ("get_connection_status", {}),
    ("get_profile", {}),
    ("get_one_rep_maxes", {}),
    ("get_gear", {}),
    ("get_gear", {"gear_uuid": GEAR}),
    ("get_devices", {}),
    ("get_devices", {"device_id": 1}),
    *[("get_achievements", {"kind": kind}) for kind in get_args(AchievementKind)],
    ("get_golf", {}),
    ("get_golf", {"scorecard_id": 1, "include_shots": True}),
    ("get_daily_overview", {}),
    *[("get_day_details", {"data_type": kind}) for kind in get_args(DayDataType)],
    *[("get_health_data_range", {"data_type": kind}) for kind in get_args(HealthDataType)],
    ("get_womens_health", {}),
    ("get_training_overview", {}),
    *[
        ("get_training_data_range", {"data_type": name, "aggregation": choice})
        for name, metric in TRAINING_METRICS.items()
        for choice in metric.aggregations
    ],
    *[
        ("get_training_data_range", {"data_type": name, "sport": sport})
        for name, metric in TRAINING_METRICS.items()
        for sport in metric.sports
    ],
    ("list_activities", {"start_date": "2026-01-01", "search": "long", "favorites_only": True}),
    ("get_activity_details", {"activity_id": 1, "include": list(get_args(Section))}),
    ("get_activity_timeseries", {"activity_id": 1}),
    ("get_activity_totals", {}),
    ("export_activity", {"activity_id": 1}),
    ("update_activity", {"activity_id": 1, "name": "Tempo"}),
    ("set_activity_gear", {"activity_id": 1, "gear_uuid": GEAR}),
    ("set_activity_gear", {"activity_id": 1, "gear_uuid": GEAR, "linked": False}),
    ("get_workouts", {"sport": "running"}),
    ("get_workout", {"workout_id": 1}),
    ("find_exercises", {"muscle": "chest", "equipment": "barbell"}),
    ("get_calendar", {}),
    ("get_training_plans", {}),
    ("get_training_plans", {"plan_id": 1}),
    ("create_workout", {"name": "Easy", "sport": "running", "steps": STEPS}),
    ("schedule_workout", {"workout_id": 1, "date": "today"}),
    ("reschedule_workout", {"schedule_id": 1, "date": "2026-03-12"}),
    ("replace_workout", {"workout_id": 1, "name": "Easy", "sport": "running", "steps": STEPS}),
    ("get_nutrition", {}),
    ("search_foods", {"query": "oats"}),
    ("search_foods", {"barcode": "01234567"}),
    ("get_lifestyle_log", {"list_behaviors": True}),
    ("log_weight", {"weight": 70}),
    ("log_weight", {"weight": 70, "body_fat_percent": 15}),
    ("log_hydration", {"amount_ml": 250}),
    ("log_blood_pressure", {"systolic": 120, "diastolic": 80}),
    ("log_lifestyle_behavior", {"behavior_id": 1}),
    *[
        ("delete_item", {"kind": kind, "item_id": "1", "date": "today"})
        for kind in get_args(DeletableKind)
        if kind != "food_log"  # refuses to delete what is not in the log; see test_deletion
    ],
]
# These cannot work with empty answers, so they have tests of their own.
TESTED_ELSEWHERE = {
    "create_manual_activity",
    "log_food",
    "quick_add_food",
    "send_workout_to_device",
}


@pytest.mark.parametrize("empty", [{}, []], ids=["object", "list"])
@pytest.mark.parametrize(("tool", "arguments"), CALLS)
def test_tool_fits_the_library(
    assistant: Assistant, fake: FakeGarmin, tool: str, arguments: dict[str, Any], empty: Any
) -> None:
    fake.default = empty
    try:
        assistant.call(tool, **arguments)
    except ToolFailed as exc:
        assert "Unexpected problem" not in str(exc)


def test_every_change_warns_when_the_outcome_is_unknown(connect: Connect, fake: FakeGarmin) -> None:
    """Or the assistant would try again and record the same thing twice."""
    assistant = connect()
    fake.default = lambda request: {} if request.method == "GET" else Reply(502)
    changes = {
        name for name, tool in assistant.tools().items() if not tool.annotations.read_only_hint
    }
    silent = {"export_activity"}  # only writes a local file

    for tool, arguments in CALLS:
        if tool in changes - silent:
            with pytest.raises(ToolFailed, match="may or may not have been saved"):
                assistant.call(tool, **arguments)


def test_every_tool_is_covered(assistant: Assistant) -> None:
    assert set(assistant.tools()) == {tool for tool, _ in CALLS} | TESTED_ELSEWHERE


@pytest.mark.parametrize("view", VIEWS, ids=lambda view: view.uri)
def test_resource_fits_the_library(assistant: Assistant, fake: FakeGarmin, view: Any) -> None:
    fake.default = {}
    if view.uri == "garmin://stats/daily":
        fake.on("GET", "/usersummary-service/usersummary/daily", {"totalSteps": 1})
    assistant.read(view.uri)


@pytest.mark.parametrize(
    ("choices", "table"),
    [
        (HealthDataType, RANGE_METRICS),
        (DayDataType, DAY_METRICS),
        (TrainingDataType, TRAINING_METRICS),
        (AchievementKind, _ACHIEVEMENTS),
        (Section, SECTIONS),
    ],
)
def test_choices_shown_to_the_model_match_the_code(choices: Any, table: dict[str, Any]) -> None:
    assert list(get_args(choices)) == list(table)
