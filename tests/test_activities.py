import pytest
from mcp.server.fastmcp.exceptions import ToolError

from garmin_mcp.tools.activities import (
    get_activity_details,
    get_activity_splits,
    list_activities,
)


async def test_list_activities_recent(fake_garmin):
    result = await list_activities(limit=5)
    assert fake_garmin.called("get_activities") == [((0, 5, None), {})]
    summary = result[0]
    assert summary.activity_id == 123456789
    assert summary.activity_type == "running"
    assert summary.duration_minutes == 30.0
    assert summary.distance_km == 5.0
    assert summary.average_speed_kmh == 10.01


async def test_list_activities_uses_server_side_date_query(fake_garmin):
    await list_activities(start_date="2026-03-01", end_date="2026-03-31")
    assert fake_garmin.called("get_activities_by_date") == [
        (("2026-03-01", "2026-03-31", None), {})
    ]
    assert fake_garmin.called("get_activities") == []


async def test_list_activities_end_date_requires_start(fake_garmin):
    with pytest.raises(ToolError, match="start_date"):
        await list_activities(end_date="2026-03-31")


async def test_list_activities_clamps_limit(fake_garmin):
    await list_activities(limit=1000)
    assert fake_garmin.called("get_activities") == [((0, 100, None), {})]


async def test_activity_details_curated_drops_heavy_payload(fake_garmin):
    details = await get_activity_details("123456789")
    assert details["summaryDTO"]["averageHR"] == 152
    assert details["activity_type"] == "running"
    assert "metadataDTO" not in details


async def test_activity_details_include_raw(fake_garmin):
    details = await get_activity_details("123456789", include_raw=True)
    assert "metadataDTO" in details


async def test_activity_splits_trims_laps(fake_garmin):
    splits = await get_activity_splits("123456789")
    assert splits["laps"] == [
        {"lapIndex": 1, "distance": 1000.0, "duration": 360.0, "averageHR": 150}
    ]
