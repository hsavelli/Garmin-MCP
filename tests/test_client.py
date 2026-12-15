"""The shared session: login from tokens, rate limits, retries and ranges."""

import json
import os
import threading
from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
import requests
from anyio.from_thread import BlockingPortal

from garmin_mcp_server.client import GarminClient, split_range
from garmin_mcp_server.config import Settings
from garmin_mcp_server.errors import (
    InvalidRequestError,
    LoginRequiredError,
    NoDataError,
    RateLimitedError,
    UpstreamError,
)

from .conftest import FakeGarmin, Reply, Request, write_tokens

STEPS = "/usersummary-service/stats/steps/daily"
DEVICES = "/device-service/deviceregistration/devices"
PROFILE = "/userprofile-service/socialProfile"
WEIGHT = "/weight-service/user-weight"
ZONE = "/userprofile-service/userprofile/personal-information"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def garmin(settings: Settings, clock: Clock) -> GarminClient:
    return GarminClient(settings, clock=clock)


# --- logging in ---------------------------------------------------------------------------


def test_logs_in_once_for_simultaneous_calls(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin
) -> None:
    fake.on("GET", DEVICES, [])
    calls: dict[str, Callable[[Any], Any]] = {
        str(number): lambda api: api.get_devices() for number in range(8)
    }

    portal.call(garmin.gather, calls)

    assert len(fake.asked(DEVICES)) == 8
    assert len(fake.asked(PROFILE)) == 1


def test_without_tokens_it_says_how_to_log_in(
    portal: BlockingPortal, garmin: GarminClient, settings: Settings, fake: FakeGarmin
) -> None:
    (settings.token_store / "garmin_tokens.json").unlink()

    with pytest.raises(LoginRequiredError, match=r"garmin-mcp login.*Never ask"):
        portal.call(garmin.call, lambda api: api.get_devices())

    assert fake.requests == []


def test_login_in_a_terminal_is_picked_up_without_a_restart(
    portal: BlockingPortal, garmin: GarminClient, settings: Settings, fake: FakeGarmin
) -> None:
    (settings.token_store / "garmin_tokens.json").unlink()
    fake.on("GET", DEVICES, [{"deviceId": 1}])
    with pytest.raises(LoginRequiredError):
        portal.call(garmin.call, lambda api: api.get_devices())

    write_tokens(settings.token_store)

    assert portal.call(garmin.call, lambda api: api.get_devices()) == [{"deviceId": 1}]


def test_token_file_readable_by_others_is_restricted(
    portal: BlockingPortal, garmin: GarminClient, settings: Settings, fake: FakeGarmin
) -> None:
    path = settings.token_store / "garmin_tokens.json"
    path.chmod(0o644)
    fake.on("GET", DEVICES, [])

    portal.call(garmin.call, lambda api: api.get_devices())

    assert path.stat().st_mode & 0o777 == 0o600


def test_symlinked_token_file_is_refused(
    portal: BlockingPortal,
    garmin: GarminClient,
    settings: Settings,
    fake: FakeGarmin,
    tmp_path: Any,
) -> None:
    path = settings.token_store / "garmin_tokens.json"
    path.rename(tmp_path / "elsewhere.json")
    settings.token_store.rmdir()
    settings.token_store.symlink_to(tmp_path)
    if os.geteuid() == 0:  # a link that root made is trusted
        os.chown(settings.token_store, 1000, 1000, follow_symlinks=False)

    with pytest.raises(LoginRequiredError, match="not safe"):
        portal.call(garmin.call, lambda api: api.get_devices())
    assert fake.requests == []


def test_rejected_tokens_do_not_hammer_garmin(
    portal: BlockingPortal,
    garmin: GarminClient,
    settings: Settings,
    fake: FakeGarmin,
    clock: Clock,
) -> None:
    fake.on("GET", PROFILE, Reply(401))
    for _ in range(3):
        with pytest.raises(LoginRequiredError):
            portal.call(garmin.call, lambda api: api.get_devices())
    first_round = len(fake.asked(PROFILE))

    clock.now += 301
    with pytest.raises(LoginRequiredError):
        portal.call(garmin.call, lambda api: api.get_devices())

    assert len(fake.asked(PROFILE)) == 2 * first_round


def test_tokens_replaced_by_another_process_are_loaded_after_a_401(
    portal: BlockingPortal, garmin: GarminClient, settings: Settings, fake: FakeGarmin
) -> None:
    fake.on("GET", DEVICES, [{"deviceId": 1}])
    portal.call(garmin.call, lambda api: api.get_devices())

    # Another copy of the server refreshed the tokens, which made ours invalid.
    write_tokens(settings.token_store, "second")
    answers = iter([Reply(401), Reply(401)])
    fake.on("GET", DEVICES, lambda _: next(answers, [{"deviceId": 2}]))

    assert portal.call(garmin.call, lambda api: api.get_devices()) == [{"deviceId": 2}]
    assert len(fake.asked(PROFILE)) == 2
    saved = json.loads((settings.token_store / "garmin_tokens.json").read_text())
    assert fake.asked(DEVICES)[-1].authorization == f"Bearer {saved['di_token']}"


def test_401_with_unchanged_tokens_asks_for_a_login(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin
) -> None:
    fake.on("GET", DEVICES, Reply(401))

    with pytest.raises(LoginRequiredError):
        portal.call(garmin.call, lambda api: api.get_devices())


class Expiry:
    """Garmin refuses the first access token, until the session is renewed."""

    def __init__(self, fake: FakeGarmin, settings: Settings) -> None:
        self.path = settings.token_store / "garmin_tokens.json"
        self.old = json.loads(self.path.read_text())["di_token"]
        self.over = False
        for path, answer in ((PROFILE, {"displayName": "abc"}), (DEVICES, [{"deviceId": 1}])):
            fake.on("GET", path, lambda request, answer=answer: self._answer(request, answer))

    def _answer(self, request: Request, answer: Any) -> Any:
        return Reply(401) if self.over and self.old in request.authorization else answer


RENEWED = Reply(body={"access_token": "renewed", "refresh_token": "next"})


@pytest.mark.parametrize("running", [True, False], ids=["while running", "at the start"])
@pytest.mark.parametrize(
    ("outage", "error", "pause"),
    [
        (Reply(503), UpstreamError, 1),
        (requests.ConnectionError("no route"), UpstreamError, 1),
        (Reply(429), RateLimitedError, 61),
    ],
    ids=["503", "network", "429"],
)
def test_an_outage_while_renewing_is_not_a_lost_login(
    portal: BlockingPortal,
    garmin: GarminClient,
    settings: Settings,
    fake: FakeGarmin,
    clock: Clock,
    outage: Any,
    error: type[Exception],
    pause: float,
    running: bool,
) -> None:
    expiry = Expiry(fake, settings)
    if running:
        portal.call(garmin.call, lambda api: api.get_devices())
    expiry.over = True
    fake.renewal = outage
    with pytest.raises(error):
        portal.call(garmin.call, lambda api: api.get_devices())

    fake.renewal = RENEWED
    clock.now += pause
    assert portal.call(garmin.call, lambda api: api.get_devices()) == [{"deviceId": 1}]
    assert json.loads(expiry.path.read_text())["di_token"] == "renewed"


def test_a_refused_renewal_asks_for_a_login(
    portal: BlockingPortal, garmin: GarminClient, settings: Settings, fake: FakeGarmin
) -> None:
    Expiry(fake, settings).over = True
    with pytest.raises(LoginRequiredError):
        portal.call(garmin.call, lambda api: api.get_devices())
    asked = fake.renewals

    with pytest.raises(LoginRequiredError):
        portal.call(garmin.call, lambda api: api.get_devices())
    assert fake.renewals == asked


# --- rate limits and failures -------------------------------------------------------------


def test_rate_limit_pauses_all_requests(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin, clock: Clock
) -> None:
    fake.on("GET", DEVICES, Reply(429))
    with pytest.raises(RateLimitedError, match="Wait 61 seconds"):
        portal.call(garmin.call, lambda api: api.get_devices())
    sent = len(fake.requests)

    clock.now += 30
    with pytest.raises(RateLimitedError, match="Wait 31 seconds"):
        portal.call(garmin.call, lambda api: api.get_goals())
    assert len(fake.requests) == sent

    clock.now += 31
    fake.on("GET", DEVICES, [])
    assert portal.call(garmin.call, lambda api: api.get_devices()) == []


def test_repeated_rate_limits_wait_longer_up_to_a_limit(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin, clock: Clock
) -> None:
    fake.on("GET", DEVICES, Reply(429))
    waits = []
    for _ in range(6):
        with pytest.raises(RateLimitedError) as caught:
            portal.call(garmin.call, lambda api: api.get_devices())
        waits.append(caught.value.retry_after)
        clock.now += caught.value.retry_after or 0

    assert waits == [60, 120, 240, 480, 900, 900]


def test_one_burst_of_rate_limits_counts_once(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin
) -> None:
    together = threading.Barrier(4)

    def answer(_: Request) -> Reply:
        together.wait(5)
        return Reply(429)

    fake.on("GET", DEVICES, answer)
    calls: dict[str, Callable[[Any], Any]] = {
        str(number): lambda api: api.get_devices() for number in range(4)
    }
    with pytest.raises(RateLimitedError):
        portal.call(garmin.gather, calls)

    with pytest.raises(RateLimitedError) as caught:
        portal.call(garmin.call, lambda api: api.get_devices())
    assert caught.value.retry_after == 60


def test_retry_after_header_is_respected(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin
) -> None:
    fake.on("GET", DEVICES, Reply(429, headers={"Retry-After": "300"}))
    with pytest.raises(RateLimitedError, match="Wait 301 seconds"):
        portal.call(garmin.call, lambda api: api.get_devices())


def test_a_long_retry_after_is_respected(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin, clock: Clock
) -> None:
    fake.on("GET", DEVICES, Reply(429, headers={"Retry-After": "3600"}))
    with pytest.raises(RateLimitedError):
        portal.call(garmin.call, lambda api: api.get_devices())
    sent = len(fake.requests)

    clock.now += 3500
    with pytest.raises(RateLimitedError):
        portal.call(garmin.call, lambda api: api.get_devices())
    assert len(fake.requests) == sent


def test_a_success_in_between_does_not_shorten_the_pauses(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin, clock: Clock
) -> None:
    fake.on("GET", DEVICES, Reply(429))
    fake.on("GET", "/goal-service", [])
    waits = []
    for pause in (0, 0, 0, 3600):
        clock.now += pause
        portal.call(garmin.call, lambda api: api.get_goals())
        with pytest.raises(RateLimitedError) as caught:
            portal.call(garmin.call, lambda api: api.get_devices())
        waits.append(caught.value.retry_after)
        clock.now += caught.value.retry_after or 0

    assert waits == [60, 120, 240, 60]


def test_reads_survive_a_short_outage(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin
) -> None:
    answers = iter([Reply(503), requests.ConnectionError("reset")])
    fake.on("GET", DEVICES, lambda _: next(answers, [{"deviceId": 1}]))

    assert portal.call(garmin.call, lambda api: api.get_devices()) == [{"deviceId": 1}]


@pytest.mark.parametrize("failure", [Reply(502), requests.Timeout("slow")])
def test_changes_are_never_sent_twice(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin, failure: Any
) -> None:
    fake.on("POST", WEIGHT, failure)

    with pytest.raises(UpstreamError, match="may or may not have been saved"):
        portal.call(lambda: garmin.call(lambda api: api.add_weigh_in(70), write=True))

    assert len(fake.asked(WEIGHT, "POST")) == 1


def test_no_network_is_not_mistaken_for_a_bad_login(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin
) -> None:
    fake.on("GET", PROFILE, requests.ConnectionError("no route"))
    with pytest.raises(UpstreamError, match="could not be reached"):
        portal.call(garmin.call, lambda api: api.get_devices())

    fake.on("GET", PROFILE, {"displayName": "abc"})
    fake.on("GET", DEVICES, [])
    assert portal.call(garmin.call, lambda api: api.get_devices()) == []


def test_programming_errors_are_not_hidden(portal: BlockingPortal, garmin: GarminClient) -> None:
    with pytest.raises(AttributeError):
        portal.call(garmin.call, lambda api: api.no_such_method())


def test_at_most_four_requests_run_at_once(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin
) -> None:
    lock = threading.Lock()
    full = threading.Event()
    running = 0
    most = 0

    def answer(_: Request) -> list[Any]:
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
            if running == 4:
                full.set()
        full.wait(5)
        with lock:
            running -= 1
        return []

    fake.on("GET", DEVICES, answer)
    portal.call(garmin.gather, {str(n): lambda api: api.get_devices() for n in range(12)})

    assert most == 4


# --- several requests ---------------------------------------------------------------------


def test_one_missing_section_does_not_hide_the_others(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin
) -> None:
    fake.on("GET", DEVICES, [{"deviceId": 1}])
    fake.on("GET", "/goal-service", Reply(500))

    found = portal.call(
        garmin.gather,
        {"goals": lambda api: api.get_goals(), "devices": lambda api: api.get_devices()},
    )

    assert found["devices"] == [{"deviceId": 1}]
    assert "could not be reached" in found["goals"]["unavailable"]
    assert list(found) == ["goals", "devices"]


def test_all_sections_missing_is_an_error(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin
) -> None:
    with pytest.raises(NoDataError):
        portal.call(garmin.gather, {"devices": lambda api: api.get_devices()})


def test_long_ranges_are_split_and_joined_in_order(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin
) -> None:
    def answer(request: Request) -> list[dict[str, str]]:
        start, end = request.path.split("/")[-2:]
        return [{"calendarDate": start}, {"calendarDate": end}]

    fake.on("GET", STEPS, answer)
    rows = portal.call(
        lambda: garmin.series(
            lambda api, start, end: api.get_daily_steps(start, end),
            date(2026, 1, 1),
            date(2026, 3, 10),
        )
    )

    assert [row["calendarDate"] for row in rows] == [
        "2026-01-01",
        "2026-01-28",
        "2026-01-29",
        "2026-02-25",
        "2026-02-26",
        "2026-03-10",
    ]


def test_a_failing_piece_fails_the_whole_range(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin
) -> None:
    """A trend with a silent gap would be worse than an error."""
    fake.on("GET", STEPS, lambda r: Reply(500) if "2026-01-29" in r.path else [{"totalSteps": 1}])

    with pytest.raises(UpstreamError):
        portal.call(
            lambda: garmin.series(
                lambda api, start, end: api.get_daily_steps(start, end),
                date(2026, 1, 1),
                date(2026, 3, 10),
            )
        )


@pytest.mark.parametrize(
    ("days", "pieces"), [(1, 1), (27, 1), (28, 1), (29, 2), (56, 2), (57, 3), (366, 14)]
)
def test_split_range_covers_every_day_once(days: int, pieces: int) -> None:
    start = date(2026, 1, 1)
    end = date.fromordinal(start.toordinal() + days - 1)
    split = split_range(start, end, 28)

    covered = [
        ordinal
        for first, last in split
        for ordinal in range(first.toordinal(), last.toordinal() + 1)
    ]
    assert covered == list(range(start.toordinal(), end.toordinal() + 1))
    assert len(split) == pieces
    assert all((last - first).days < 28 for first, last in split)


# --- dates --------------------------------------------------------------------------------


def test_today_is_the_day_in_the_garmin_time_zone(
    portal: BlockingPortal, settings: Settings, fake: FakeGarmin
) -> None:
    """These two places are 25 hours apart, so their dates always differ."""
    days = []
    for zone in ("Pacific/Pago_Pago", "Pacific/Kiritimati"):
        fake.on("GET", "/userprofile-service/userprofile/personal-information", {"timeZone": zone})
        days.append(portal.call(GarminClient(settings).day, "today"))

    assert days[0] < days[1]


def test_simultaneous_first_calls_agree_on_the_time_zone(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin
) -> None:
    """The library hands out this computer's zone while another call is still asking."""
    started = threading.Event()

    def answer(_: Request) -> dict[str, str]:
        started.wait(0.2)
        return {"timeZone": "Pacific/Kiritimati"}

    fake.on("GET", ZONE, answer)
    zones = portal.call(
        garmin.gather, {str(number): lambda api: str(api.now().tzinfo) for number in range(4)}
    )
    assert set(zones.values()) == {"Pacific/Kiritimati"}
    assert len(fake.asked(ZONE)) == 1


def test_the_time_zone_is_asked_for_again_after_an_outage(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin, clock: Clock
) -> None:
    fake.on("GET", ZONE, Reply(503))
    assert portal.call(garmin.call, lambda api: api.get_user_timezone()) is None
    asked = len(fake.asked(ZONE))
    portal.call(garmin.call, lambda api: api.get_user_timezone())
    assert len(fake.asked(ZONE)) == asked

    fake.on("GET", ZONE, {"timeZone": "Asia/Tokyo"})
    clock.now += 61
    assert portal.call(garmin.call, lambda api: api.get_user_timezone()) == "Asia/Tokyo"


def test_a_profile_without_a_time_zone_is_asked_only_once(
    portal: BlockingPortal, garmin: GarminClient, fake: FakeGarmin, clock: Clock
) -> None:
    fake.on("GET", ZONE, {})
    fake.on("GET", DEVICES, [])
    for _ in range(3):
        portal.call(garmin.call, lambda api: api.get_devices())
        clock.now += 600
    assert len(fake.asked(ZONE)) == 1


@pytest.mark.parametrize(
    ("start", "end", "message"),
    [
        ("2026-02-30", "2026-03-01", "not a real date"),
        ("2026-03-02", "2026-03-01", "is after end_date"),
        ("2025-01-01", "2026-03-01", "the limit is 30"),
    ],
)
def test_bad_ranges_are_explained(
    portal: BlockingPortal, garmin: GarminClient, start: str, end: str, message: str
) -> None:
    with pytest.raises(InvalidRequestError, match=message):
        portal.call(lambda: garmin.date_range(start, end, default_days=7, max_days=30))


def test_tokens_never_reach_the_logs(
    portal: BlockingPortal,
    garmin: GarminClient,
    settings: Settings,
    fake: FakeGarmin,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("DEBUG")
    fake.on("GET", DEVICES, Reply(500, {"message": "broken"}))
    with pytest.raises(UpstreamError):
        portal.call(garmin.call, lambda api: api.get_devices())

    saved = json.loads((settings.token_store / "garmin_tokens.json").read_text())
    assert caplog.text
    assert saved["di_token"] not in caplog.text
    assert saved["di_refresh_token"] not in caplog.text
