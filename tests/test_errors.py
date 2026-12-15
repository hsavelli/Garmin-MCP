"""Library failures become advice that the model can act on."""

from typing import Any

import pytest
import requests
from garminconnect import (
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)

from garmin_mcp_server.errors import (
    InvalidRequestError,
    LoginRequiredError,
    NoDataError,
    RateLimitedError,
    UpstreamError,
    translate,
)


def http_error(status: int, text: str = "") -> GarminConnectConnectionError:
    error: Any = GarminConnectConnectionError(text or f"API Error {status}")
    error.response = requests.Response()
    error.response.status_code = status
    return error  # type: ignore[no-any-return]


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (GarminConnectAuthenticationError("no"), LoginRequiredError),
        (GarminConnectTooManyRequestsError("slow down"), RateLimitedError),
        (http_error(401), LoginRequiredError),
        (http_error(403), InvalidRequestError),
        (http_error(404), NoDataError),
        (http_error(429), RateLimitedError),
        (http_error(500), UpstreamError),
        (GarminConnectConnectionError("Connection error: reset"), UpstreamError),
        (GarminConnectConnectionError("No heart rate data received"), NoDataError),
        (requests.Timeout("slow"), UpstreamError),
        (ValueError("weight must be positive"), InvalidRequestError),
    ],
)
def test_kinds(error: Exception, kind: type[Exception]) -> None:
    assert type(translate(error)) is kind


def test_the_reason_garmin_gives_is_passed_on() -> None:
    error = translate(http_error(400, "API Error 400 - Invalid sport\n type"))
    assert str(error) == "Garmin rejected this request (HTTP 400): Invalid sport type"


def test_status_is_found_behind_a_wrapper() -> None:
    wrapper = GarminConnectConnectionError("Cannot add gear: gear not found")
    wrapper.__cause__ = http_error(404)
    assert type(translate(wrapper, write=True)) is NoDataError


def test_unclear_writes_warn_about_duplicates() -> None:
    assert "recorded twice" in str(translate(http_error(502), write=True))
    assert "recorded twice" not in str(translate(http_error(502)))


@pytest.mark.parametrize("bug", [TypeError("x"), KeyError("x"), AttributeError("x")])
def test_bugs_are_returned_unchanged(bug: Exception) -> None:
    assert translate(bug) is bug
