"""One shared, resilient Garmin Connect session.

The ``garminconnect`` library is synchronous, so every call runs in a worker thread.
This module owns what has to hold across calls: a single lazy login from saved tokens,
a concurrency limit, a cooldown after rate limiting, and picking up tokens that another
process refreshed. It never handles a password; see ``cli.py`` for logging in.
"""

import json
import logging
import os
import re
import time
from collections.abc import Callable, Mapping
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import anyio
import anyio.to_thread
from garminconnect import Garmin, GarminConnectAuthenticationError
from garminconnect.client import token_file_path

from .config import Settings
from .errors import (
    LOGIN_HINT,
    GarminMcpError,
    InvalidRequestError,
    LoginRequiredError,
    NoDataError,
    RateLimitedError,
    UpstreamError,
    translate,
)

logger = logging.getLogger(__name__)

MAX_CONCURRENT_REQUESTS = 4
FIRST_COOLDOWN_S = 60.0
MAX_COOLDOWN_S = 15 * 60.0
# Garmin may ask for a longer pause than we would choose, but not for an endless one.
MAX_RETRY_AFTER_S = 24 * 3600.0
# How long to work with this computer's time zone before asking Garmin again.
TIME_ZONE_RETRY_S = 60.0
# How long to remember that the saved tokens were refused, unless the file changes.
REJECTION_MEMORY_S = 5 * 60.0
# Garmin rejects longer ranges on its per-day statistics endpoints.
CHUNK_DAYS = 28

type Call[T] = Callable[[Garmin], T]


class Session(Garmin):
    """The library's client, plus the reason why renewing the session last failed.

    The access token is renewed with a longer-lived one when it runs out. If that fails the
    library goes on with the old token, and all that is left to see is Garmin refusing it.
    That looks like a lost login, even if the renewal only met a short outage.
    """

    def __init__(self, **options: Any) -> None:
        super().__init__(**options)
        self._renewal_error: Exception | None = None
        renew = self.client._refresh_di_token

        def watched() -> None:
            self._renewal_error = None
            try:
                renew()
            except Exception as exc:
                self._renewal_error = exc
                raise

        self.client._refresh_di_token = watched  # type: ignore[method-assign]

    def run[T](self, fn: Callable[[Garmin], T]) -> T:
        """Call ``fn``, and explain a refused session by the renewal if that was the cause."""
        try:
            return fn(self)
        except Exception as exc:
            if isinstance(translate(exc), LoginRequiredError):
                self._raise_if_renewal_can_still_work()
            raise

    def _raise_if_renewal_can_still_work(self) -> None:
        error = self._renewal_error
        if error is None:
            return  # nothing was renewed, or it worked and the new token is refused as well
        if isinstance(error, GarminConnectAuthenticationError):
            status = re.search(r"failed: (\d{3})$", str(error))
            if status is None or int(status[1]) in (400, 401, 403):
                return  # Garmin does not accept the long-lived token either
            if int(status[1]) == 429:
                raise RateLimitedError("Garmin is rate limiting this account.") from error
        raise UpstreamError(
            "The Garmin session has to be renewed, but Garmin's login service did not answer as "
            "it should. Nothing was changed. Try again in a minute; there is no need to log in."
        ) from error


def token_file(settings: Settings) -> Path:
    """Return the token file, refusing paths that could be redirected by a symlink."""
    try:
        return token_file_path(str(settings.token_store))
    except ValueError as exc:
        raise LoginRequiredError(f"The Garmin token location is not safe to use: {exc}") from exc


def open_session(settings: Settings) -> Session:
    """Log in from saved tokens. Blocking: runs in a worker thread."""
    path = token_file(settings)
    if not path.is_file():
        raise LoginRequiredError(f"Not connected to Garmin yet. {LOGIN_HINT}")
    _restrict_permissions(path)
    api = Session(is_cn=settings.china, retry_attempts=2, retry_min_wait=0.5, retry_max_wait=5.0)
    api.run(lambda _: api.login(str(settings.token_store)))
    return api


def load_time_zone(api: Garmin) -> None:
    """Fetch the time zone of the user's profile, which decides what "today" is.

    The library does this by itself when it first needs the zone, but only once: after a
    failure, or for a call made while another one is asking, it uses this computer's zone.
    """
    info = api.connectapi(
        f"{api.garmin_connect_personal_information_url}/{quote(api.display_name or '', safe='')}"
    )
    zone = info.get("timeZone") if isinstance(info, dict) else None
    if isinstance(zone, str) and zone:
        api.time_zone = zone


def _restrict_permissions(path: Path) -> None:
    """Make sure other users on this machine cannot read the saved tokens."""
    if os.name == "posix" and path.stat().st_mode & 0o077:
        logger.warning("Garmin token file was readable by other users; restricting it")
        path.chmod(0o600)


class GarminClient:
    """Async access to a single Garmin account."""

    def __init__(
        self,
        settings: Settings,
        *,
        connect: Callable[[Settings], Session] = open_session,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings
        self._connect = connect
        self._clock = clock
        self._session: Session | None = None
        self._ask_time_zone_at: float | None = 0.0  # None: Garmin answered
        self._login_lock = anyio.Lock()
        self._limiter = anyio.CapacityLimiter(MAX_CONCURRENT_REQUESTS)
        self._blocked_until = 0.0
        self._cooldown = FIRST_COOLDOWN_S
        self._rejected: tuple[int, float] | None = None  # (token file version, until)

    async def call[T](self, fn: Call[T], *, write: bool = False) -> T:
        """Run ``fn`` with the logged-in library client.

        ``write`` only changes the advice given when Garmin does not answer. Requests
        that change data are never retried after such a failure.
        """
        session = await self._get_session()
        try:
            return await self._run(lambda: session.run(fn), write=write)
        except LoginRequiredError:
            # A 401 means nothing was processed, so one retry is safe even for a write.
            if not await self._tokens_replaced(session):
                raise
        session = await self._get_session()
        return await self._run(lambda: session.run(fn), write=write)

    async def gather(
        self, calls: Mapping[str, Call[Any]], *, optional: bool = False
    ) -> dict[str, Any]:
        """Run several reads at once and return their results by name.

        One unavailable section must not hide the others: it is reported in place. Login
        and rate-limit problems affect everything, so those are raised. So is a failure of
        every section, unless they are ``optional`` because the caller has something to show.
        """
        results: dict[str, Any] = {}
        failures: dict[str, GarminMcpError] = {}

        async def run(name: str, fn: Call[Any]) -> None:
            try:
                results[name] = await self.call(fn)
            except GarminMcpError as exc:
                failures[name] = exc

        async with anyio.create_task_group() as tasks:
            for name, fn in calls.items():
                tasks.start_soon(run, name, fn)

        for exc in failures.values():
            if isinstance(exc, LoginRequiredError | RateLimitedError):
                raise exc
            if not results and not optional:
                raise exc
        return {
            name: results[name] if name in results else {"unavailable": str(failures[name])}
            for name in calls
        }

    async def series(
        self,
        fetch: Callable[[Garmin, str, str], Any],
        start: date,
        end: date,
        *,
        key: str | None = None,
        chunk_days: int | None = CHUNK_DAYS,
    ) -> list[Any]:
        """Fetch a date range in pieces Garmin accepts and join the rows.

        ``key`` names the list inside responses that wrap it in an object.
        """
        pieces = list(split_range(start, end, chunk_days))
        answers: list[Any] = [None] * len(pieces)
        failures: list[Exception] = []

        async def run(index: int, first: date, last: date) -> None:
            try:
                answers[index] = await self.call(
                    lambda api: fetch(api, first.isoformat(), last.isoformat())
                )
            except GarminMcpError as exc:
                failures.append(exc)

        async with anyio.create_task_group() as tasks:
            for index, (first, last) in enumerate(pieces):
                tasks.start_soon(run, index, first, last)
        if failures:
            raise failures[0]
        return [row for answer in answers for row in _rows(answer, key)]

    async def day(self, value: str) -> date:
        """Resolve ``today``, ``yesterday`` or ``YYYY-MM-DD``.

        "Today" is the user's day in their Garmin time zone, not this machine's.
        """
        if value in ("today", "yesterday"):
            today = await self.call(lambda api: api.today())
            return today if value == "today" else today - timedelta(days=1)
        try:
            return date.fromisoformat(value)
        except ValueError:
            raise InvalidRequestError(f"{value} is not a real date (use YYYY-MM-DD)") from None

    async def date_range(
        self, start: str | None, end: str | None, *, default_days: int, max_days: int
    ) -> tuple[date, date]:
        """Resolve a range that ends today by default and is ``default_days`` long."""
        last = await self.day(end or "today")
        first = await self.day(start) if start else last - timedelta(days=default_days - 1)
        if first > last:
            raise InvalidRequestError(f"start_date {first} is after end_date {last}")
        days = (last - first).days + 1
        if days > max_days:
            raise InvalidRequestError(
                f"That range is {days} days long; the limit is {max_days}. Ask for a shorter one."
            )
        return first, last

    async def _get_session(self) -> Session:
        async with self._login_lock:
            if self._session is None:
                self._session = await self._open_session()
                self._ask_time_zone_at = 0.0
            if self._ask_time_zone_at is not None and self._clock() >= self._ask_time_zone_at:
                await self._load_time_zone(self._session)
            return self._session

    async def _open_session(self) -> Session:
        version = _token_version(self.settings)
        if self._rejected and self._rejected[0] == version and self._clock() < self._rejected[1]:
            raise LoginRequiredError(f"Garmin did not accept the saved session. {LOGIN_HINT}")
        try:
            session = await self._run(lambda: self._connect(self.settings))
        except LoginRequiredError:
            if version is not None:
                self._rejected = (version, self._clock() + REJECTION_MEMORY_S)
            raise
        self._rejected = None
        return session

    async def _load_time_zone(self, session: Session) -> None:
        """Ask for the time zone before anything else uses the session.

        Most people's computer and watch are in the same zone, so go on without an answer
        instead of failing everything, and ask again later.
        """
        try:
            await self._run(lambda: session.run(load_time_zone))
        except NoDataError:
            pass  # the profile has none
        except GarminMcpError as exc:
            logger.warning("Using this computer's time zone for now: %s", exc)
            self._ask_time_zone_at = self._clock() + TIME_ZONE_RETRY_S
            return
        self._ask_time_zone_at = None

    async def _run[T](self, fn: Callable[[], T], *, write: bool = False) -> T:
        self._raise_if_cooling_down()
        try:
            return await anyio.to_thread.run_sync(fn, limiter=self._limiter, abandon_on_cancel=True)
        except Exception as exc:
            error = translate(exc, write=write)
            if isinstance(error, RateLimitedError):
                self._start_cooldown(error.retry_after)
                self._raise_if_cooling_down()
            if error is exc:
                raise
            logger.info("Garmin request failed: %s", error)
            raise error from exc

    def _start_cooldown(self, retry_after: float | None) -> None:
        since_last = self._clock() - self._blocked_until
        if since_last < 0:
            return  # another request of the same burst already started the pause
        if since_last > MAX_COOLDOWN_S:
            self._cooldown = FIRST_COOLDOWN_S
        wait = max(self._cooldown, min(retry_after or 0.0, MAX_RETRY_AFTER_S))
        self._blocked_until = self._clock() + wait
        self._cooldown = min(self._cooldown * 2, MAX_COOLDOWN_S)
        logger.warning("Garmin is rate limiting this account; pausing for %.0f s", wait)

    def _raise_if_cooling_down(self) -> None:
        remaining = self._blocked_until - self._clock()
        if remaining > 0:
            raise RateLimitedError(
                "Garmin is rate limiting this account, so no requests are being sent. "
                f"Wait {int(remaining) + 1} seconds before trying again.",
                remaining,
            )

    async def _tokens_replaced(self, rejected: Session) -> bool:
        """Drop a rejected session; return whether newer tokens are there to try.

        Several MCP clients each run their own copy of this server on one token file.
        Garmin may replace the refresh token on use, so the copy that refreshed first
        leaves the others with stale tokens. A fresh ``login`` in a terminal looks the same.
        """
        async with self._login_lock:
            if self._session is not rejected:
                return True
            self._session = None
        saved = await anyio.to_thread.run_sync(_read_access_token, self.settings)
        return saved is not None and saved != rejected.client.di_token


def _token_version(settings: Settings) -> int | None:
    """Identify the current contents of the token file without reading them."""
    try:
        return token_file(settings).stat().st_mtime_ns
    except (OSError, LoginRequiredError):
        return None


def _read_access_token(settings: Settings) -> str | None:
    try:
        token = json.loads(token_file(settings).read_text(encoding="utf-8")).get("di_token")
    except (OSError, ValueError, AttributeError, LoginRequiredError):
        return None
    return token if isinstance(token, str) else None


def split_range(start: date, end: date, chunk_days: int | None) -> list[tuple[date, date]]:
    """Split an inclusive range into consecutive pieces of at most ``chunk_days``."""
    if chunk_days is None:
        return [(start, end)]
    pieces = []
    while start <= end:
        last = min(start + timedelta(days=chunk_days - 1), end)
        pieces.append((start, last))
        start = last + timedelta(days=1)
    return pieces


def _rows(answer: Any, key: str | None) -> list[Any]:
    if isinstance(answer, dict) and key in answer:
        answer = answer[key]  # otherwise keep the whole answer: better unwrapped than lost
    if not answer:
        return []
    return answer if isinstance(answer, list) else [answer]
