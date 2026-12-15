"""Turn Garmin's responses into something small and private enough for a model to read.

Raw responses are mostly null fields, account identifiers and sample arrays with
thousands of points. Coordinates are removed unless the caller asked for them, because
activities usually start at the user's home.
"""

import json
from collections.abc import Iterable, Mapping
from typing import Any

from .errors import InvalidRequestError

# About 20-25k tokens, which is what common MCP clients accept in one result.
MAX_RESULT_CHARS = 80_000

_ACCOUNT_KEYS = frozenset(
    {
        "userid",
        "userpk",
        "userprofileid",
        "profileid",
        "playerprofileid",
        "owneruserprofileid",
        "userprofilepk",
        "userprofilenumber",
        "userdailysummaryid",
        "ownerid",
        "ownerdisplayname",
        "ownerfullname",
        "ownerprofileimageurl",
        "profileimageurl",
        "profileimageurllarge",
        "profileimageurlmedium",
        "profileimageurlsmall",
        "ownerprofileimageurllarge",
        "ownerprofileimageurlmedium",
        "ownerprofileimageurlsmall",
        "userroles",
        "userinfodto",
        "displaynameid",
        "garminguid",
        "serialnumber",
        "unitid",
        "accesscontrolruledto",
        "privacyprotected",
    }
)
_LOCATION_KEYS = frozenset({"lat", "lon", "lng", "latlng", "minlat", "maxlat", "minlon", "maxlon"})
_LOCATION_PARTS = ("latitude", "longitude", "polyline", "geopoint")
# Sample series that Garmin sends as lists of objects instead of lists of numbers.
_SERIES_KEYS = frozenset(
    {
        "hrvreadings",
        "hrvdata",
        "sleepmovement",
        "sleepheartrate",
        "sleepstress",
        "sleepbodybattery",
        "wellnessepochspo2datadtolist",
        "wellnessepochrespirationdatadtolist",
        "wellnessepochrespirationaverageslist",
    }
)
_GRAM_FIELDS = frozenset({"weight", "boneMass", "muscleMass"})


def is_location(name: str) -> bool:
    """Tell whether a field holds coordinates."""
    key = name.lower()
    return key in _LOCATION_KEYS or any(part in key for part in _LOCATION_PARTS)


def _is_series(key: str, items: list[Any]) -> bool:
    if key in _SERIES_KEYS:
        return True
    return all(isinstance(item, list | tuple) for item in items) or all(
        isinstance(item, int | float) for item in items
    )


def _sample(items: list[Any], count: int) -> list[Any]:
    """Pick ``count`` evenly spaced items, always keeping the first and the last."""
    if count == 1:
        return [items[-1]]
    step = (len(items) - 1) / (count - 1)
    return [items[round(index * step)] for index in range(count)]


def compact(value: Any, *, max_points: int = 0, locations: bool = False, key: str = "") -> Any:
    """Drop nulls, account identifiers and coordinates, and thin out sample series.

    A series longer than ``max_points`` is replaced by an object that says how many samples
    there were, so a thinned series is never mistaken for the whole one.
    """
    if isinstance(value, Mapping):
        result = {}
        for name, item in value.items():
            folded = str(name).lower()
            if item is None or folded in _ACCOUNT_KEYS:
                continue
            if not locations and is_location(folded):
                continue
            item = compact(item, max_points=max_points, locations=locations, key=folded)
            if item not in ({}, [], ""):
                result[str(name)] = item
        return result
    if isinstance(value, list | tuple):
        items = list(value)
        if len(items) > max(max_points, 3) and _is_series(key, items):
            if max_points == 0:
                return {"samples_omitted": len(items)}
            shown = [
                compact(item, max_points=max_points, locations=locations)
                for item in _sample(items, max_points)
            ]
            return {"total_samples": len(items), "shown_evenly_spaced": shown}
        return [compact(item, max_points=max_points, locations=locations) for item in items]
    return value


def pick(source: Any, names: Iterable[str]) -> dict[str, Any]:
    """Copy the named fields that are present and not null."""
    if not isinstance(source, Mapping):
        return {}
    return {name: source[name] for name in names if source.get(name) is not None}


def grams_to_kg(row: Any) -> Any:
    """Garmin reports body weight in grams, which reads like an error. Use kilograms.

    Nothing Garmin reports in kilograms comes near the threshold, so a value that already
    is in kilograms stays as it is.
    """
    if not isinstance(row, Mapping):
        return row
    result = {}
    for name, value in row.items():
        if name in _GRAM_FIELDS and isinstance(value, int | float) and value >= 500:
            result[f"{name}Kg"] = round(value / 1000, 2)
        else:
            result[name] = value
    return result


def table(rows: Any) -> Any:
    """Turn a list of similar objects into columns and rows, so names are sent once."""
    if not isinstance(rows, list) or not rows or not all(isinstance(r, Mapping) for r in rows):
        return rows
    columns = list(dict.fromkeys(name for row in rows for name in row))
    return {"columns": columns, "rows": [[row.get(name) for name in columns] for row in rows]}


def to_json(value: Any) -> str:
    """Serialize a result, refusing one too large to be useful."""
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    if len(text) > MAX_RESULT_CHARS:
        raise InvalidRequestError(
            f"The result is too large to return ({len(text):,} characters). Ask for less: a "
            "shorter date range, a lower limit, fewer sections or fewer points."
        )
    return text
