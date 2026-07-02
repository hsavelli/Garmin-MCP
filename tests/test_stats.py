from datetime import date

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from garmin_mcp.tools.stats import get_daily_stats, get_stats_range


async def test_get_daily_stats_maps_fields(fake_garmin):
    stats = await get_daily_stats("2026-06-28")
    assert stats.date == "2026-06-28"
    assert stats.total_steps == 10500
    assert stats.total_distance_km == 8.2
    assert stats.sleep_hours == 7.5
    assert stats.body_battery_highest == 90


async def test_get_daily_stats_defaults_to_today(fake_garmin):
    stats = await get_daily_stats()
    assert stats.date == date.today().isoformat()


async def test_get_stats_range_one_call_per_day(fake_garmin):
    result = await get_stats_range("2026-06-01", "2026-06-03")
    assert len(result) == 3
    assert len(fake_garmin.called("get_stats")) == 3


async def test_get_stats_range_rejects_long_ranges(fake_garmin):
    with pytest.raises(ToolError, match="31"):
        await get_stats_range("2026-01-01", "2026-06-01")
    assert fake_garmin.calls == []
