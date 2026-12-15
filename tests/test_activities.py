"""Recorded activities."""

from typing import Any

import pytest

from garmin_mcp_server.config import Settings

from .conftest import TODAY, Assistant, FakeGarmin, Reply, Request, ToolFailed

SEARCH = "/activitylist-service/activities/search/activities"
TYPES = "/activity-service/activity/activityTypes"
ACTIVITY = "/activity-service/activity/1"
GEAR = "01234567-89ab-cdef-0123-456789abcdef"

RUN = {
    "activityId": 1,
    "activityName": "Morning Run",
    "activityType": {"typeKey": "running"},
    "startTimeLocal": "2026-03-09 07:00:00",
    "distance": 10000.0,
    "duration": 3000.0,
    "movingDuration": 2950.0,
    "elevationGain": 84.6,
    "averageHR": 148.0,
    "activityTrainingLoad": 120.4,
    "calories": 640.0,
    "startLatitude": 52.1,
    "startLongitude": 4.3,
    "ownerFullName": "Somebody",
}
RIDE = {
    **RUN,
    "activityId": 2,
    "activityName": "Ride",
    "activityType": {"typeKey": "road_biking"},
    "startTimeLocal": "2026-02-27 18:00:00",
    "distance": 30000.0,
    "duration": 3600.0,
    "movingDuration": 3600.0,
}


@pytest.fixture(autouse=True)
def activity_types(fake: FakeGarmin) -> None:
    fake.on(
        "GET",
        TYPES,
        [
            {"typeId": 17, "typeKey": "all", "parentTypeId": None},
            {"typeId": 1, "typeKey": "running", "parentTypeId": 17},
            {"typeId": 6, "typeKey": "trail_running", "parentTypeId": 1},
            {"typeId": 2, "typeKey": "cycling", "parentTypeId": 17},
            {"typeId": 13, "typeKey": "strength_training", "parentTypeId": 29},
            {"typeId": 29, "typeKey": "fitness_equipment", "parentTypeId": 17},
        ],
    )


def pages(*activities: dict[str, Any], size: int = 100) -> Any:
    """Answer like Garmin: from ``start``, at most ``size`` at a time."""

    def answer(request: Request) -> list[dict[str, Any]]:
        start = int(request.param("start") or 0)
        limit = min(int(request.param("limit") or 0), size)
        return list(activities[start : start + limit])

    return answer


def test_list_is_readable_and_private(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("GET", SEARCH, pages(RUN, RIDE))

    found = assistant.call("list_activities")

    run, ride = found["activities"]
    assert run == {
        "id": 1,
        "name": "Morning Run",
        "type": "running",
        "start": "2026-03-09 07:00:00",
        "duration_minutes": 50.0,
        "distance_km": 10.0,
        "elevation_gain_m": 85,
        "calories": 640,
        "avg_hr": 148.0,
        "training_load": 120,
        "pace_per_km": "5:00",
    }
    assert ride["avg_speed_kmh"] == 30.0
    assert "pace_per_km" not in ride
    assert found["next_offset"] is None


def test_filters_are_applied_by_garmin(assistant: Assistant, fake: FakeGarmin) -> None:
    """Version 1 filtered the newest few itself, so older activities were never found."""
    fake.on("GET", SEARCH, pages(RUN))

    found = assistant.call(
        "list_activities",
        start_date="2024-05-01",
        end_date="2024-05-31",
        activity_type="Trail Running",
        search="long",
        limit=1,
    )

    (request,) = fake.asked(SEARCH)
    assert {name: values[0] for name, values in request.query.items()} == {
        "start": "0",
        "limit": "1",
        "startDate": "2024-05-01",
        "endDate": "2024-05-31",
        "activityType": "running",
        "activitySubType": "trail_running",
        "search": "long",
    }
    assert found["next_offset"] == 1


@pytest.mark.parametrize(
    ("given", "filters"),
    [
        ("running", ("running", None)),
        ("strength", ("fitness_equipment", "strength_training")),
        ("biking", ("cycling", None)),
    ],
)
def test_activity_type_names(
    assistant: Assistant, fake: FakeGarmin, given: str, filters: tuple[str, str | None]
) -> None:
    fake.on("GET", SEARCH, [])
    assistant.call("list_activities", activity_type=given)
    (request,) = fake.asked(SEARCH)
    assert (request.param("activityType"), request.param("activitySubType")) == filters


def test_unknown_activity_type_suggests_names(assistant: Assistant) -> None:
    with pytest.raises(ToolFailed, match=r"no activity type 'trail_runing'.*trail_running"):
        assistant.call("list_activities", activity_type="trail runing")


def test_totals_count_every_page_once(assistant: Assistant, fake: FakeGarmin) -> None:
    """Garmin may return less than a full page before the end."""
    many = [{**RUN, "activityId": number} for number in range(130)]
    fake.on("GET", SEARCH, pages(*many, RIDE | {"activityId": 999}, size=40))

    found = assistant.call("get_activity_totals", start_date="2026-01-01")

    assert found["total"]["count"] == 131
    assert found["total"]["distance_km"] == 1330.0
    assert [(row["type"], row["count"]) for row in found["by_type"]] == [
        ("running", 130),
        ("road_biking", 1),
    ]
    assert found["by_type"][0]["duration_hours"] == 108.33
    assert fake.asked(SEARCH)[0].param("excludeChildren") == "true"


@pytest.mark.parametrize(
    ("group_by", "names"),
    [
        ("week", ["2026-02-23", "2026-03-09"]),
        ("month", ["2026-02", "2026-03"]),
        ("year", ["2026"]),
    ],
)
def test_totals_per_period(
    assistant: Assistant, fake: FakeGarmin, group_by: str, names: list[str]
) -> None:
    fake.on("GET", SEARCH, pages(RUN, RIDE))
    found = assistant.call("get_activity_totals", group_by=group_by)
    assert [row[group_by] for row in found[f"by_{group_by}"]] == names


def test_details_hide_the_location_unless_asked(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on(
        "GET",
        ACTIVITY,
        {
            "activityId": 1,
            "activityName": "Morning Run",
            "userProfileId": 42,
            "summaryDTO": {"distance": 10000.0, "startLatitude": 52.1, "startLongitude": 4.3},
        },
    )
    fake.on(
        "GET",
        f"{ACTIVITY}/splits",
        {"lapDTOs": [{"lapIndex": 1, "distance": 1000, "startLatitude": 52.1}]},
    )
    fake.on("GET", f"{ACTIVITY}/hrTimeInZones", Reply(404))

    hidden = assistant.call("get_activity_details", activity_id=1)
    assert hidden["summary"] == {"distance": 10000.0}
    assert hidden["splits"] == {"columns": ["lapIndex", "distance"], "rows": [[1, 1000]]}
    assert "unavailable" in hidden["hr_zones"]
    assert "52.1" not in str(hidden)
    assert "42" not in str(hidden)

    shown = assistant.call("get_activity_details", activity_id=1, include=[], include_gps=True)
    assert shown["summary"]["startLatitude"] == 52.1


def test_samples_by_name_with_units(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on(
        "GET",
        f"{ACTIVITY}/details",
        {
            "metricDescriptors": [
                {"metricsIndex": 0, "key": "directHeartRate", "unit": {"key": "bpm", "factor": 1}},
                {"metricsIndex": 1, "key": "directLatitude", "unit": {"key": "dd", "factor": 1}},
            ],
            "activityDetailMetrics": [{"metrics": [120.0, 52.1]}, {"metrics": [150.0, 52.2]}],
        },
    )

    found = assistant.call("get_activity_timeseries", activity_id=1, max_points=50)

    assert found["samples"] == {"columns": ["directHeartRate"], "rows": [[120.0], [150.0]]}
    assert found["units"] == {"directHeartRate": "bpm"}
    assert fake.asked(f"{ACTIVITY}/details")[0].param("maxChartSize") == "50"

    with pytest.raises(ToolFailed, match=r"directPower.*Available: directHeartRate"):
        assistant.call("get_activity_timeseries", activity_id=1, metrics=["directPower"])
    with pytest.raises(ToolFailed, match="unless include_gps is true"):
        assistant.call("get_activity_timeseries", activity_id=1, metrics=["directLatitude"])


def test_export_is_private_and_stays_in_its_folder(
    assistant: Assistant, fake: FakeGarmin, settings: Settings
) -> None:
    fake.on("GET", "/download-service/export/gpx/activity/1", Reply(body=b"<gpx/>"))
    folder = settings.export_dir
    victim = folder.parent / "victim.txt"
    victim.write_text("keep me")
    folder.mkdir()
    (folder / "activity_1.gpx").symlink_to(victim)

    found = assistant.call("export_activity", activity_id=1)

    path = folder / "activity_1.gpx"
    assert found == {"saved_to": str(path), "bytes": 6}
    assert path.read_bytes() == b"<gpx/>"
    assert path.stat().st_mode & 0o777 == 0o600
    assert not path.is_symlink()
    assert victim.read_text() == "keep me"
    assert [item.name for item in folder.iterdir()] == ["activity_1.gpx"]


def test_edit_sends_only_what_changes(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("PUT", ACTIVITY, Reply(204))

    assistant.call("update_activity", activity_id=1, name="Tempo", activity_type="trail_running")

    (request,) = fake.changes()
    assert request.body == {
        "activityId": "1",
        "activityName": "Tempo",
        "activityTypeDTO": {"typeId": 6, "typeKey": "trail_running", "parentTypeId": 1},
    }
    with pytest.raises(ToolFailed, match="Nothing to change"):
        assistant.call("update_activity", activity_id=1)


def test_manual_activity(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("POST", "/activity-service/activity", {"activityId": 77, "activityName": "Yoga"})

    found = assistant.call(
        "create_manual_activity",
        name="Commute",
        activity_type="cycling",
        duration_minutes=30,
        distance_km=8.5,
        start_time="2026-03-10T08:15",
    )

    assert found == {"created": {"activityId": 77, "activityName": "Yoga"}}
    (request,) = fake.changes()
    assert request.body["activityName"] == "Commute"
    assert request.body["activityTypeDTO"] == {"typeKey": "cycling"}
    assert request.body["accessControlRuleDTO"] == {"typeId": 2, "typeKey": "private"}
    assert request.body["timeZoneUnitDTO"] == {"unitKey": "America/Los_Angeles"}
    assert request.body["summaryDTO"] == {
        "startTimeLocal": "2026-03-10T08:15:00.000",
        "distance": 8500,
        "duration": 1800,
    }


def test_manual_activity_just_ended_in_the_users_time_zone(
    assistant: Assistant, fake: FakeGarmin
) -> None:
    fake.on("POST", "/activity-service/activity", {"activityId": 77})
    assistant.call(
        "create_manual_activity", name="Run", activity_type="running", duration_minutes=30
    )
    (request,) = fake.changes()
    assert request.body["summaryDTO"]["startTimeLocal"] == f"{TODAY}T18:00:00.000"


def test_missing_gear_is_not_reported_as_maybe_saved(
    assistant: Assistant, fake: FakeGarmin
) -> None:
    """The library wraps this 404 in an error without a status."""
    with pytest.raises(ToolFailed, match="Garmin has nothing here"):
        assistant.call("set_activity_gear", activity_id=1, gear_uuid=GEAR)


def test_missing_sections_do_not_hide_the_activity(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("GET", ACTIVITY, {"activityId": 1, "summaryDTO": {"distance": 5000}})
    fake.on("GET", f"{ACTIVITY}/weather", Reply(404))

    found = assistant.call("get_activity_details", activity_id=1, include=["weather"])

    assert found["summary"] == {"distance": 5000}
    assert "nothing here" in found["weather"]["unavailable"]


def test_manual_activity_somewhere_else(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("POST", "/activity-service/activity", {"activityId": 77})
    activity = {"name": "Run", "activity_type": "running", "duration_minutes": 30}

    assistant.call("create_manual_activity", **activity, time_zone="Asia/Tokyo")

    (request,) = fake.changes()
    assert request.body["timeZoneUnitDTO"] == {"unitKey": "Asia/Tokyo"}
    assert request.body["summaryDTO"]["startTimeLocal"] == "2026-03-11T10:00:00.000"
    for wrong in ("Mars/Olympus", "../../etc/passwd"):
        with pytest.raises(ToolFailed, match="is not a time zone"):
            assistant.call("create_manual_activity", **activity, time_zone=wrong)


def test_manual_activity_is_not_filed_under_a_guessed_time_zone(
    assistant: Assistant, fake: FakeGarmin
) -> None:
    fake.on("GET", "/userprofile-service/userprofile/personal-information", {})
    with pytest.raises(ToolFailed, match="Ask the user and give time_zone"):
        assistant.call(
            "create_manual_activity", name="Run", activity_type="running", duration_minutes=30
        )
    assert fake.changes() == []


@pytest.mark.parametrize("given", [GEAR, GEAR.replace("-", "")])
def test_gear_ids_are_written_as_each_address_expects(
    assistant: Assistant, fake: FakeGarmin, given: str
) -> None:
    """Garmin's newer addresses list gear with dashes, the older ones without."""
    fake.default = {}
    assistant.call("get_gear", gear_uuid=given)
    assistant.call("set_activity_gear", activity_id=1, gear_uuid=given)

    plain = GEAR.replace("-", "")
    assert {request.path for request in fake.requests if "/gear-service" in request.path} == {
        f"/gear-service/gear/v2/{GEAR}",
        f"/gear-service/gear/stats/{plain}",
        f"/gear-service/gear/link/{plain}/activity/1",
    }
