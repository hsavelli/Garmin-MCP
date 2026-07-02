import pytest
from mcp.server.fastmcp.exceptions import ToolError

from garmin_mcp.tools.health import (
    get_health_data_range,
    get_sleep,
    log_hydration,
    log_weight,
)


async def test_get_sleep_summary(fake_garmin):
    summary = await get_sleep("2026-06-28")
    assert summary["duration_hours"] == 7.0
    assert summary["deep_minutes"] == 90.0
    assert summary["sleep_score"] == 82
    assert summary["average_overnight_hrv"] == 58.0
    # per-minute arrays must not leak into the summary
    assert "sleepLevels" not in summary


async def test_get_sleep_include_raw(fake_garmin):
    raw = await get_sleep("2026-06-28", include_raw=True)
    assert "sleepLevels" in raw


async def test_health_range_drops_intraday_arrays(fake_garmin):
    result = await get_health_data_range("heart_rate", "2026-06-01", "2026-06-02")
    assert len(result) == 2
    day = result[0]
    assert day["date"] == "2026-06-01"
    assert day["restingHeartRate"] == 52
    assert "heartRateValues" not in day


async def test_health_range_hrv_keeps_summary_only(fake_garmin):
    result = await get_health_data_range("hrv", "2026-06-01", "2026-06-01")
    assert result == [{"date": "2026-06-01", "hrv_summary": {"weeklyAvg": 55}}]


async def test_health_range_enforces_cap(fake_garmin):
    with pytest.raises(ToolError, match="31"):
        await get_health_data_range("sleep", "2026-01-01", "2026-12-31")


async def test_log_weight_uses_add_weigh_in_without_unit_conversion(fake_garmin):
    message = await log_weight(75.5, "kg")
    assert fake_garmin.called("add_weigh_in") == [((), {"weight": 75.5, "unitKey": "kg"})]
    assert "75.5 kg" in message


async def test_log_weight_lbs_passes_unit_through(fake_garmin):
    await log_weight(180, "lbs")
    assert fake_garmin.called("add_weigh_in") == [((), {"weight": 180, "unitKey": "lbs"})]


async def test_log_hydration_passes_date_as_cdate(fake_garmin):
    await log_hydration(500, "2026-06-28")
    assert fake_garmin.called("add_hydration_data") == [
        ((500,), {"cdate": "2026-06-28"})
    ]
