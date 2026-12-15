"""Failures the assistant can act on, and the mapping from library exceptions to them.

Every ``GarminMcpError`` message is written to be shown to the model. Anything that
``translate`` does not recognise is a bug: it is re-raised unchanged, so the MCP SDK
logs the traceback locally and sends the client only a generic message.
"""

import json
import re
from collections.abc import Iterator

import requests
from garminconnect import (
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectConsentRequiredError,
    GarminConnectTooManyRequestsError,
)

LOGIN_HINT = (
    "Ask the user to log in from a terminal, with the command that starts this server plus the "
    "word login (for example `garmin-mcp login` or `python garmin_mcp.py login`). Never ask for "
    "a Garmin password in chat."
)

_STATUS = re.compile(r"\b(?:API Error|HTTP) (\d{3})\b")
# What the library says when Garmin answers without content.
_NO_DATA = re.compile(r"^No .*\breceived\b")
_DETAIL = re.compile(r"API Error \d{3} - (.{1,200})", re.DOTALL)


class GarminMcpError(Exception):
    """A failure whose message is safe and useful to show to the model."""


class LoginRequiredError(GarminMcpError):
    """There is no usable Garmin session."""


class RateLimitedError(GarminMcpError):
    """Garmin asked us to slow down."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class NoDataError(GarminMcpError):
    """Garmin has nothing at that address."""


class InvalidRequestError(GarminMcpError):
    """The arguments do not describe a request Garmin would accept."""


class UpstreamError(GarminMcpError):
    """Garmin could not be reached, or failed."""


def _causes(exc: BaseException) -> Iterator[BaseException]:
    """Walk an exception and what caused it: the library often wraps the HTTP error."""
    current: BaseException | None = exc
    while current is not None:
        yield current
        current = current.__cause__


def status_of(exc: BaseException) -> int | None:
    """Return the HTTP status behind a library exception, if there is one."""
    for current in _causes(exc):
        status = getattr(getattr(current, "response", None), "status_code", None)
        if isinstance(status, int):
            return status
        if match := _STATUS.search(str(current)):
            return int(match.group(1))
    return None


def _retry_after(exc: BaseException) -> float | None:
    for current in _causes(exc):
        headers = getattr(getattr(current, "response", None), "headers", None)
        value = headers.get("Retry-After") if headers is not None else None
        if isinstance(value, str) and value.strip().isdigit():
            return float(value)
    return None


def translate(exc: Exception, *, write: bool = False) -> Exception:
    """Map a library or network exception to a ``GarminMcpError``."""
    if isinstance(exc, GarminMcpError):
        return exc

    status = status_of(exc)
    if isinstance(exc, GarminConnectTooManyRequestsError) or status == 429:
        return RateLimitedError("Garmin is rate limiting this account.", _retry_after(exc))
    if isinstance(exc, GarminConnectAuthenticationError) or status == 401:
        return LoginRequiredError(f"Garmin did not accept the saved session. {LOGIN_HINT}")
    if isinstance(exc, GarminConnectConsentRequiredError):
        return InvalidRequestError(
            "Garmin refused to store this because the account has not agreed to data uploads. "
            "The user has to allow it in their Garmin Connect account settings."
        )
    if status == 404 or (status is None and _NO_DATA.match(str(exc))):
        return NoDataError(
            "Garmin has nothing here: there is no such item, nothing was recorded, or this "
            "account or device does not have the feature."
        )
    if status == 403:
        return InvalidRequestError(
            "Garmin refused this request (HTTP 403). The item may belong to someone else, or the "
            "feature may not be available to this account."
        )
    if status is not None and 400 <= status < 500:
        detail = _DETAIL.search(str(exc))
        reason = f": {' '.join(detail.group(1).split())}" if detail else ""
        return InvalidRequestError(f"Garmin rejected this request (HTTP {status}){reason}")
    if isinstance(
        exc,
        GarminConnectConnectionError | requests.RequestException | json.JSONDecodeError,
    ):
        cause = f"HTTP {status}" if status is not None else "network or server problem"
        if write:
            return UpstreamError(
                f"Garmin did not confirm this change ({cause}). It may or may not have been "
                "saved: look it up before trying again, so it is not recorded twice."
            )
        return UpstreamError(f"Garmin could not be reached ({cause}). Try again in a minute.")
    if isinstance(exc, ValueError):
        # The library validates arguments before sending anything and says what is wrong.
        return InvalidRequestError(str(exc))
    return exc
