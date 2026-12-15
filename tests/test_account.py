"""Connection, profile, devices, gear and achievements, and the resources."""

from typing import Any

import pytest
import requests

from garmin_mcp_server.config import Access, Settings

from .conftest import TIME_ZONE, TODAY, Assistant, Connect, FakeGarmin, Request, ToolFailed

LAST_USED = "/device-service/deviceservice/mylastused"
DEVICES = "/device-service/deviceregistration/devices"
SOLAR = "/web-gateway/solar"

OLD_RESOURCES = [
    "garmin://activities/recent",
    "garmin://activities/last",
    "garmin://stats/daily",
    "garmin://health/heart-rate",
    "garmin://health/resting-heart-rate",
    "garmin://health/hrv",
    "garmin://health/sleep",
    "garmin://health/stress",
    "garmin://health/body-composition",
    "garmin://health/respiration",
    "garmin://health/spo2",
    "garmin://health/hydration",
    "garmin://fitness/training-status",
    "garmin://fitness/max-metrics",
    "garmin://fitness/personal-records",
    "garmin://goals/active",
    "garmin://badges/earned",
    "garmin://device/info",
    "garmin://device/solar",
]


def test_connection_status(connect: Connect, fake: FakeGarmin) -> None:
    fake.on("GET", LAST_USED, {"lastUsedDeviceName": "fenix 8", "userProfileNumber": 42})

    assert connect(Access.READ).call("get_connection_status") == {
        "connected": True,
        "now": f"{TODAY}T18:30-07:00",
        "timezone": TIME_ZONE,
        "units": "metric",
        "access": "read",
        "last_sync": {"lastUsedDeviceName": "fenix 8"},
    }


def test_connection_status_never_claims_a_connection_it_does_not_have(
    assistant: Assistant, fake: FakeGarmin
) -> None:
    fake.on("GET", LAST_USED, requests.ConnectionError("offline"))
    with pytest.raises(ToolFailed, match="could not be reached"):
        assistant.call("get_connection_status")


def test_profile_hides_account_numbers(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.default = [{"zone1Floor": 98, "userProfilePk": 42}]
    found = assistant.call("get_profile")
    assert found["profile"] == {"measurementSystem": "metric", "weightKg": 71.5, "height": 178.0}
    assert found["heart_rate_zones"] == [{"zone1Floor": 98}]


def test_devices_without_the_list_of_capabilities(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on(
        "GET",
        DEVICES,
        [{"deviceId": 3, "productDisplayName": "fenix 8", "hrvCapable": True, "serialNumber": "S"}],
    )
    assert assistant.call("get_devices") == {
        "devices": [{"deviceId": 3, "productDisplayName": "fenix 8"}]
    }


def test_gear_is_listed_in_pages(assistant: Assistant, fake: FakeGarmin) -> None:
    def answer(request: Request) -> list[dict[str, Any]]:
        start, limit = int(request.param("start") or 0), int(request.param("limit") or 0)
        return [{"uuid": str(number)} for number in range(5)][start : start + limit]

    fake.on("GET", "/gear-service/gear/v2/list", answer)

    first = assistant.call("get_gear", limit=3)
    assert first["next_offset"] == 3
    last = assistant.call("get_gear", limit=3, offset=3)
    assert last == {"next_offset": None, "gear": [{"uuid": "3"}, {"uuid": "4"}]}


def test_long_lists_of_badges_are_paged(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on("GET", "/badge-service/badge/earned", [{"badgeId": number} for number in range(300)])
    data = assistant.call("get_achievements", kind="earned_badges", limit=2, offset=10)["data"]
    assert data == {"total": 300, "items": [{"badgeId": 10}, {"badgeId": 11}]}


def test_resources_of_version_1_are_still_there(assistant: Assistant) -> None:
    assert assistant.resources() == OLD_RESOURCES


def test_solar_resource_asks_devices_that_may_have_a_panel(
    assistant: Assistant, fake: FakeGarmin
) -> None:
    """Version 1 called a library method that does not exist."""
    fake.on(
        "GET",
        DEVICES,
        [
            {"deviceId": 3, "productDisplayName": "Instinct Solar"},
            {"deviceId": 4, "productDisplayName": "Index S2", "solarPanel": False},
            {"deviceId": 5, "productDisplayName": "Edge"},
        ],
    )
    fake.on("GET", f"{SOLAR}/3", {"deviceSolarInput": {"solarDailyDataDTOs": [{"gain": 12}]}})
    fake.on("GET", f"{SOLAR}/5", {})

    assert assistant.read("garmin://device/solar") == {
        "Instinct Solar": {"solarDailyDataDTOs": [{"gain": 12}]}
    }
    assert [request.path for request in fake.asked(SOLAR)] == [
        f"{SOLAR}/3/{TODAY}/{TODAY}",
        f"{SOLAR}/5/{TODAY}/{TODAY}",
    ]


def test_resource_errors_say_how_to_log_in(assistant: Assistant, settings: Settings) -> None:
    (settings.token_store / "garmin_tokens.json").unlink()
    with pytest.raises(Exception, match="garmin-mcp login"):
        assistant.read("garmin://stats/daily")


def test_group_challenges_that_are_running_and_finished(
    assistant: Assistant, fake: FakeGarmin
) -> None:
    challenges = "/adhocchallenge-service/adHocChallenge"
    fake.on("GET", f"{challenges}/nonCompleted", [{"name": "March steps"}])
    fake.on("GET", f"{challenges}/historical", [{"name": "February steps"}])

    active = assistant.call("get_achievements", kind="active_group_challenges")
    past = assistant.call("get_achievements", kind="past_group_challenges")

    assert active["data"] == {"total": 1, "items": [{"name": "March steps"}]}
    assert past["data"] == [{"name": "February steps"}]
    assert fake.asked(f"{challenges}/historical")[0].param("start") == "0"


def test_badges_resource_keeps_to_the_newest(assistant: Assistant, fake: FakeGarmin) -> None:
    fake.on(
        "GET",
        "/badge-service/badge/earned",
        [
            {"badgeId": number, "badgeEarnedDate": f"20{number // 12:02d}-{number % 12 + 1:02d}-01"}
            for number in range(300)
        ],
    )
    found = assistant.read("garmin://badges/earned")
    assert found["total"] == 300
    assert [badge["badgeId"] for badge in found["newest"]] == list(range(299, 249, -1))
