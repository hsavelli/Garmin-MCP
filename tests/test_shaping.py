"""What reaches the model: small, private, and honest about what was left out."""

from typing import Any

import pytest

from garmin_mcp_server.errors import InvalidRequestError
from garmin_mcp_server.shaping import MAX_RESULT_CHARS, compact, grams_to_kg, table, to_json


def test_drops_empty_and_account_fields_at_any_depth() -> None:
    raw = {
        "steps": 0,
        "goalMet": False,
        "note": None,
        "userProfileId": 1,
        "userProfilePK": 1,
        "empty": {"a": None},
        "days": [{"ownerId": 5, "value": 1}],
    }
    assert compact(raw) == {"steps": 0, "goalMet": False, "days": [{"value": 1}]}


@pytest.mark.parametrize(
    "name",
    ["startLatitude", "endLongitude", "lat", "lon", "geoPolylineDTO", "minLat", "directLongitude"],
)
def test_coordinates_are_opt_in(name: str) -> None:
    assert compact({name: 52.1}) == {}
    assert compact({name: 52.1}, locations=True) == {name: 52.1}


@pytest.mark.parametrize("name", ["latestValue", "longestRun", "relativeEffort", "lateness"])
def test_names_that_only_look_like_coordinates_are_kept(name: str) -> None:
    assert compact({name: 1}) == {name: 1}


def test_series_are_omitted_or_thinned_but_never_silently() -> None:
    series = list(range(100))
    assert compact({"values": series}) == {"values": {"samples_omitted": 100}}
    assert compact({"values": series}, max_points=5) == {
        "values": {"total_samples": 100, "shown_evenly_spaced": [0, 25, 50, 74, 99]}
    }
    assert compact({"values": series}, max_points=100) == {"values": series}


def test_lists_of_records_are_not_mistaken_for_series() -> None:
    laps = [{"lap": number} for number in range(50)]
    assert compact({"laps": laps}) == {"laps": laps}


def test_grams_become_kilograms_only_when_they_are_grams() -> None:
    assert grams_to_kg({"weight": 71500, "boneMass": 3200, "bmi": 22.5}) == {
        "weightKg": 71.5,
        "boneMassKg": 3.2,
        "bmi": 22.5,
    }
    assert grams_to_kg({"weight": 71.5}) == {"weight": 71.5}


def test_table_keeps_every_column() -> None:
    assert table([{"a": 1}, {"a": 2, "b": 3}]) == {
        "columns": ["a", "b"],
        "rows": [[1, None], [2, 3]],
    }
    mixed: Any = [1, {"a": 1}]
    assert table(mixed) == mixed


def test_too_large_results_are_refused_with_advice() -> None:
    with pytest.raises(InvalidRequestError, match="shorter date range"):
        to_json(["x" * MAX_RESULT_CHARS])
