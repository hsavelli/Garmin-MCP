"""Date parsing and range validation shared by tools and resources."""

from __future__ import annotations

from datetime import date, timedelta

# Cap on per-day-loop queries. Each day in a range costs one Garmin Connect
# API call, and Garmin rate-limits aggressively; a year-long range would be
# 365 serial requests.
MAX_RANGE_DAYS = 31


def parse_date(value: str | None, param: str = "date") -> date:
    """Parse a YYYY-MM-DD string, 'today', or 'yesterday'. None means today."""
    if value is None:
        return date.today()
    normalized = value.strip().lower()
    if normalized == "today":
        return date.today()
    if normalized == "yesterday":
        return date.today() - timedelta(days=1)
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise ValueError(
            f"Invalid {param} {value!r}: expected YYYY-MM-DD, 'today', or 'yesterday'."
        ) from None


def date_range(
    start_date: str, end_date: str, max_days: int = MAX_RANGE_DAYS
) -> list[date]:
    """Return every date from start to end inclusive, enforcing the range cap."""
    start = parse_date(start_date, "start_date")
    end = parse_date(end_date, "end_date")
    if end < start:
        raise ValueError(f"end_date {end} is before start_date {start}.")
    days = (end - start).days + 1
    if days > max_days:
        raise ValueError(
            f"Date range spans {days} days but the maximum per request is {max_days}. "
            f"Query the range in chunks of up to {max_days} days."
        )
    return [start + timedelta(days=offset) for offset in range(days)]
