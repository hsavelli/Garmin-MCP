"""Daily health and trends."""

from datetime import date, timedelta
from typing import Any

import pytest

from garmin_mcp_server.tools.health import _SUMMARY_FIELDS

from .conftest import TODAY, Assistant, FakeGarmin, Reply, Request, ToolFailed

SUMMARY = "/usersummary-service/usersummary/daily"
SLEEP = "/wellness-service/wellness/dailySleepData"
HRV = "/hrv-service/hrv"
READINESS = "/metrics-service/metrics/trainingreadiness"
WEIGHT = "/weight-service/weight/dateRange"
SUMMARIES = "/usersummary-service/v2/dailysummaries"


def test_overview_combines_the_day(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("GET", SUMMARY, {"totalSteps": 8123, "userProfileId": 42, "floorsAscended": None})
    fake.on("GET", SLEEP, {"dailySleepDTO": {"sleepTimeSeconds": 27000}, "sleepMovement": [1] * 9})
    fake.on("GET", HRV, {"hrvSummary": {"lastNightAvg": 55}, "hrvReadings": [{"hrvValue": 50}] * 9})
    fake.on("GET", READINESS, [{"score": 71}])

    found = assistant.call("get_daily_overview")

    assert found == {
        "date": TODAY,
        "summary": {"totalSteps": 8123},
        "sleep": {"sleepTimeSeconds": 27000},
        "hrv": {"lastNightAvg": 55},
        "training_readiness": [{"score": 71}],
    }
    assert fake.asked(SUMMARY)[0].param("calendarDate") == TODAY


def test_overview_without_hrv_still_works(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("GET", SUMMARY, {"totalSteps": 8123})
    fake.on("GET", SLEEP, {"dailySleepDTO": {"sleepTimeSeconds": 27000}})
    fake.on("GET", HRV, Reply(404))
    fake.on("GET", READINESS, Reply(500))

    found = assistant.call("get_daily_overview", date="yesterday")

    assert found["date"] == "2026-03-09"
    assert found["summary"] == {"totalSteps": 8123}
    assert "does not have the feature" in found["hrv"]["unavailable"]
    assert "could not be reached" in found["training_readiness"]["unavailable"]


def test_intraday_samples_are_thinned_and_labelled(assistant: Assistant, fake: FakeGarmin) -> None:
    samples = [[minute, 60 + minute % 7] for minute in range(720)]
    fake.on(
        "GET",
        "/wellness-service/wellness/dailyHeartRate",
        {"restingHeartRate": 48, "heartRateValues": samples},
    )

    data = assistant.call("get_day_details", data_type="heart_rate", max_points=10)["data"]

    assert data["restingHeartRate"] == 48
    assert data["heartRateValues"]["total_samples"] == 720
    shown = data["heartRateValues"]["shown_evenly_spaced"]
    assert len(shown) == 10
    assert (shown[0], shown[-1]) == (samples[0], samples[-1])


def test_a_day_without_data_says_so(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("GET", SLEEP, {})
    assert assistant.call("get_day_details", data_type="sleep")["data"] == (
        "No data recorded for this day"
    )


def test_trends_default_to_the_last_week(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("GET", "/usersummary-service/stats/steps/daily", [{"totalSteps": 1}])

    found = assistant.call("get_health_data_range", data_type="steps")

    assert (found["start_date"], found["end_date"]) == ("2026-03-04", TODAY)
    assert [request.path.split("/")[-2:] for request in fake.asked("/usersummary-service")] == [
        ["2026-03-04", TODAY]
    ]


def test_weight_is_reported_in_kilograms(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on(
        "GET",
        WEIGHT,
        {
            "dateWeightList": [
                {"calendarDate": TODAY, "weight": 71450.0, "bodyFat": 14.2, "samplePk": 9}
            ]
        },
    )

    found = assistant.call("get_health_data_range", data_type="body_composition")

    assert found["data"] == {
        "columns": ["calendarDate", "weightKg", "bodyFat", "samplePk"],
        "rows": [[TODAY, 71.45, 14.2, 9]],
    }


def test_summaries_keep_the_basics_of_every_day(assistant: Assistant, fake: FakeGarmin) -> None:
    def answer(request: Request) -> dict[str, Any]:
        return {
            "data": [
                {
                    "calendarDate": request.param("startDate"),
                    "totalSteps": 5,
                    "averageSpo2": 96,
                    "wellnessEndTimeLocal": "noise",
                }
            ]
        }

    fake.on("GET", SUMMARIES, answer)
    found = assistant.call(
        "get_health_data_range",
        data_type="daily_summary",
        start_date="2026-02-01",
        end_date="2026-03-10",
    )
    assert found["data"] == {
        "columns": ["calendarDate", "totalSteps", "averageSpo2"],
        "rows": [["2026-02-01", 5, 96], ["2026-03-01", 5, 96]],
    }

    oxygen = assistant.call("get_health_data_range", data_type="spo2", start_date=TODAY)
    assert oxygen["data"] == {"columns": ["calendarDate", "averageSpo2"], "rows": [[TODAY, 96]]}


def test_an_unexpected_wrapper_does_not_lose_data(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("GET", WEIGHT, {"somethingNew": [{"weight": 70000.0}]})
    found = assistant.call("get_health_data_range", data_type="body_composition")
    assert found["data"] == {"columns": ["somethingNew"], "rows": [[[{"weight": 70000.0}]]]}


def test_a_year_of_full_days_fits_in_one_answer(assistant: Assistant, fake: FakeGarmin) -> None:
    def answer(request: Request) -> dict[str, Any]:
        first = date.fromisoformat(request.param("startDate") or "")
        last = date.fromisoformat(request.param("endDate") or "")
        return {
            "data": [
                {
                    **dict.fromkeys(_SUMMARY_FIELDS, 12345.0),
                    "averageSpo2": 95.0,
                    "lowestSpo2": 88.0,
                    "avgWakingRespirationValue": 14.0,
                    "highestRespirationValue": 21.0,
                    "lowestRespirationValue": 9.0,
                    "calendarDate": (first + timedelta(days=number)).isoformat(),
                }
                for number in range((last - first).days + 1)
            ]
        }

    fake.on("GET", SUMMARIES, answer)
    found = assistant.call(
        "get_health_data_range", data_type="daily_summary", start_date="2025-03-10"
    )
    assert found["count"] == len(found["data"]["rows"]) == 366


def test_empty_training_answers_are_reported_as_no_data(
    assistant: Assistant, fake: FakeGarmin
) -> None:
    fake.default = []
    found = assistant.call("get_training_data_range", data_type="lactate_threshold")
    assert found["data"] == "No data in this range"


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"data_type": "mood"}, "data_type"),
        ({"data_type": "steps", "start_date": "10/03/2026"}, "start_date"),
        ({"data_type": "steps", "start_date": "2020-01-01"}, "the limit is 366"),
    ],
)
def test_bad_arguments_are_explained(
    assistant: Assistant, arguments: dict[str, Any], message: str
) -> None:
    with pytest.raises(ToolFailed, match=message):
        assistant.call("get_health_data_range", **arguments)


def test_training_metric_options_are_checked(assistant: Assistant, fake: FakeGarmin) -> None:
    with pytest.raises(ToolFailed, match="aggregation for race_predictions can be: daily or month"):
        assistant.call(
            "get_training_data_range", data_type="race_predictions", aggregation="weekly"
        )
    with pytest.raises(ToolFailed, match="sport for vo2_max can be: none"):
        assistant.call("get_training_data_range", data_type="vo2_max", sport="running")
    assert fake.requests == []


def test_current_race_predictions_are_not_shown_for_a_past_day(
    assistant: Assistant, fake: FakeGarmin
) -> None:
    fake.default = {"something": 1}
    assert "race_predictions" in assistant.call("get_training_overview")
    assert "race_predictions" not in assistant.call("get_training_overview", date="2026-01-01")
