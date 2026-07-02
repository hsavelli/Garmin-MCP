from datetime import date, timedelta

import pytest

from garmin_mcp.dates import MAX_RANGE_DAYS, date_range, parse_date


def test_parse_date_defaults_to_today():
    assert parse_date(None) == date.today()
    assert parse_date("today") == date.today()
    assert parse_date("Yesterday") == date.today() - timedelta(days=1)


def test_parse_date_iso():
    assert parse_date("2026-06-01") == date(2026, 6, 1)


def test_parse_date_invalid():
    with pytest.raises(ValueError, match="start_date"):
        parse_date("06/01/2026", "start_date")


def test_date_range_inclusive():
    days = date_range("2026-06-01", "2026-06-03")
    assert [d.isoformat() for d in days] == ["2026-06-01", "2026-06-02", "2026-06-03"]


def test_date_range_rejects_reversed():
    with pytest.raises(ValueError, match="before"):
        date_range("2026-06-03", "2026-06-01")


def test_date_range_enforces_cap():
    with pytest.raises(ValueError, match=str(MAX_RANGE_DAYS)):
        date_range("2026-01-01", "2026-03-01")
