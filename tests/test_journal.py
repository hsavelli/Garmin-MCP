"""Things logged by hand."""

from typing import Any

import pytest

from .conftest import TODAY, Assistant, FakeGarmin, Reply, ToolFailed

WEIGHT = "/weight-service/user-weight"
NUTRITION = "/nutrition-service"
HYDRATION = "/usersummary-service/usersummary/hydration/log"


@pytest.fixture
def meals(fake: FakeGarmin) -> None:
    fake.on(
        "GET",
        f"{NUTRITION}/meals",
        {
            "meals": [
                {"mealId": 11, "mealName": "BREAKFAST"},
                {"mealId": 14, "mealName": "SNACKS"},
            ]
        },
    )
    fake.on("GET", f"{NUTRITION}/settings", {"regionCode": "US", "languageCode": "en-US"})
    fake.on("PUT", f"{NUTRITION}/food/logs", {})


def test_weigh_in_uses_the_users_local_time(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("POST", WEIGHT, Reply(204))

    assistant.call("log_weight", weight=71.4, measured_at="2026-03-10T07:30")

    (request,) = fake.changes()
    assert request.body["value"] == 71.4
    assert request.body["unitKey"] == "kg"
    assert request.body["dateTimestamp"].startswith("2026-03-10T07:30:00")
    assert request.body["gmtTimestamp"].startswith("2026-03-10T14:30:00")


def test_weigh_in_without_a_time_is_now(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("POST", WEIGHT, Reply(204))
    assistant.call("log_weight", weight=157, unit="lbs")
    (request,) = fake.changes()
    assert (request.body["unitKey"], request.body["date"]) == ("lbs", TODAY)


def test_body_composition_is_uploaded_as_a_fit_file(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("POST", "/upload-service/upload", {"detailedImportResult": {}})
    assistant.call("log_weight", weight=160, unit="lbs", body_fat_percent=15)
    (request,) = fake.changes()
    assert b"body_composition.fit" in request.body
    assert b".FIT" in request.body


@pytest.mark.parametrize(
    ("date", "day", "time"),
    [("today", TODAY, "T18:30:00"), ("yesterday", "2026-03-09", "T00:00:00")],
)
def test_hydration(assistant: Assistant, fake: FakeGarmin, date: str, day: str, time: str) -> None:
    """Version 1 could not log hydration at all: it sent a date as the time of day."""
    fake.on("PUT", HYDRATION, {"calendarDate": day, "valueInML": 750.0, "userId": 42})

    found = assistant.call("log_hydration", amount_ml=250, date=date)

    (request,) = fake.changes()
    assert request.body["valueInML"] == 250
    assert request.body["calendarDate"] == day
    assert request.body["timestampLocal"].startswith(day + time)
    assert found == {"added_ml": 250, "total": {"calendarDate": day, "valueInML": 750.0}}


def test_blood_pressure(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("POST", "/bloodpressure-service/bloodpressure", {})
    assistant.call("log_blood_pressure", systolic=121, diastolic=79, pulse=58, notes="rested")
    (request,) = fake.changes()
    assert (request.body["systolic"], request.body["diastolic"]) == (121, 79)
    assert (request.body["pulse"], request.body["notes"]) == (58, "rested")

    with pytest.raises(ToolFailed, match="higher than diastolic"):
        assistant.call("log_blood_pressure", systolic=80, diastolic=90)


@pytest.mark.usefixtures("meals")
def test_food_is_logged_to_a_meal_by_name(assistant: Assistant, fake: FakeGarmin) -> None:
    assistant.call(
        "log_food",
        meal="Snack",
        food_id="3291590",
        serving_id="77",
        source="FATSECRET",
        servings=1.5,
        time="15:45",
    )
    (request,) = fake.changes()
    (item,) = request.body["foodLogItems"]
    assert request.body["mealDate"] == TODAY
    assert (item["mealId"], item["foodId"], item["servingId"]) == (14, "3291590", "77")
    assert (item["servingQty"], item["mealTime"]) == (1.5, "15:45:00")


@pytest.mark.usefixtures("meals")
def test_quick_add(assistant: Assistant, fake: FakeGarmin) -> None:
    assistant.call("quick_add_food", meal="breakfast", calories=420, name="Oats", protein_g=15)
    (request,) = fake.changes()
    assert request.path == f"{NUTRITION}/food/logs/quickAdd"
    assert "420" in str(request.body)


@pytest.mark.usefixtures("meals")
def test_unknown_meal_lists_the_real_ones(assistant: Assistant, fake: FakeGarmin) -> None:
    with pytest.raises(ToolFailed, match="Meals: breakfast, snacks"):
        assistant.call("quick_add_food", meal="second breakfast", calories=1)
    assert fake.changes() == []


def test_habits_with_their_ids(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.default = {}
    fake.on(
        "GET",
        "/lifestylelogging-service/behaviours",
        [{"behaviourId": 1, "name": "Alcohol", "measurementType": "QUANTITY", "tracked": True}],
    )
    fake.on("PUT", "/lifestylelogging-service/dailyLog/1", Reply(204))

    found = assistant.call("get_lifestyle_log", list_behaviors=True)
    assert found["behaviors"] == [
        {"behaviourId": 1, "name": "Alcohol", "measurementType": "QUANTITY", "tracked": True}
    ]

    assistant.call("log_lifestyle_behavior", behavior_id=1, amount=2)
    (request,) = fake.changes()
    assert request.path.endswith(f"/dailyLog/1/{TODAY}")
    assert request.body["logStatus"] == "YES"


def test_an_untracked_habit_comes_with_a_warning(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on(
        "GET",
        "/lifestylelogging-service/behaviours",
        [{"behaviourId": 1, "tracked": True}, {"behaviourId": 2, "tracked": False}],
    )
    fake.on("PUT", "/lifestylelogging-service/dailyLog", Reply(204))

    assert "note" not in assistant.call("log_lifestyle_behavior", behavior_id=1)
    assert "does not track" in assistant.call("log_lifestyle_behavior", behavior_id=2)["note"]


def test_a_refused_upload_is_not_reported_as_logged(assistant: Assistant, fake: FakeGarmin) -> None:
    failure = {"messages": [{"code": 202, "content": "Duplicate Activity."}]}
    fake.on("POST", "/upload-service/upload", {"detailedImportResult": {"failures": [failure]}})
    with pytest.raises(ToolFailed, match="did not store this: Duplicate Activity"):
        assistant.call("log_weight", weight=70, body_fat_percent=14)


def test_missing_upload_consent_is_explained(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("POST", WEIGHT, Reply(412, {"reasonCode": 2, "message": "consent"}))
    with pytest.raises(ToolFailed, match="has not agreed to data uploads"):
        assistant.call("log_weight", weight=70)


@pytest.mark.parametrize("arguments", [{}, {"query": "oats", "barcode": "01234567"}])
def test_food_search_needs_one_question(assistant: Assistant, arguments: dict[str, Any]) -> None:
    with pytest.raises(ToolFailed, match="either a query or a barcode"):
        assistant.call("search_foods", **arguments)
