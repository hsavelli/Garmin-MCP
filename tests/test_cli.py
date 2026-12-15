"""Logging in and out in a terminal."""

import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from garminconnect import (
    Garmin,
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)

from garmin_mcp_server import cli

from .conftest import FakeGarmin, Reply, write_tokens

PASSWORD = "correct horse"


class Login:
    """Stands in for the part of the library that talks to Garmin's login pages."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.needs_code = False
        self.good_code = "123456"
        self.saveable = True
        self.failure: Exception | None = None
        self.seen: list[Any] = []
        self.tokenstore_variable: str | None = None
        outer = self

        def login(api: Garmin, /, tokenstore: str | None = None) -> tuple[str | None, Any]:
            outer.seen.append((api.username, api.password, tokenstore))
            outer.tokenstore_variable = os.environ.get("GARMINTOKENS")
            if outer.failure:
                raise outer.failure
            if outer.needs_code:
                return "needs_mfa", {"state": 1}
            outer._finish(api)
            return None, None

        def resume(api: Garmin, state: dict[str, Any], code: str) -> tuple[None, None]:
            outer.seen.append((state, code))
            if code != outer.good_code:
                raise GarminConnectAuthenticationError("bad code")
            outer._finish(api)
            return None, None

        monkeypatch.setattr(Garmin, "login", login)
        monkeypatch.setattr(Garmin, "resume_login", resume)

    def _finish(self, api: Garmin) -> None:
        api.full_name = "Test Runner"
        if self.saveable:
            api.client.di_token = "new-token"
            api.client.di_refresh_token = "new-refresh"
            api.client.di_client_id = "client"


@pytest.fixture
def garmin_login(monkeypatch: pytest.MonkeyPatch) -> Login:
    return Login(monkeypatch)


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "store"
    monkeypatch.setenv("GARMINTOKENS", str(folder))
    return folder


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Answers typed at the prompts, after the password."""
    answers = ["me@example.com"]

    def supply() -> Iterator[str]:
        while answers:
            yield answers.pop(0)

    source = supply()
    monkeypatch.setattr("builtins.input", lambda _: next(source))
    monkeypatch.setattr("getpass.getpass", lambda _: PASSWORD)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    return answers


@pytest.mark.usefixtures("typed")
def test_login_saves_a_private_session(
    garmin_login: Login, store: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["login"]) == 0

    path = store / "garmin_tokens.json"
    assert json.loads(path.read_text()) == {
        "di_token": "new-token",
        "di_refresh_token": "new-refresh",
        "di_client_id": "client",
    }
    assert path.stat().st_mode & 0o777 == 0o600
    assert store.stat().st_mode & 0o777 == 0o700
    assert garmin_login.seen == [("me@example.com", PASSWORD, None)]
    printed = capsys.readouterr()
    assert "Connected as Test Runner" in printed.out
    for secret in (PASSWORD, "new-token", "new-refresh"):
        assert secret not in printed.out + printed.err


@pytest.mark.usefixtures("typed")
def test_login_does_not_resume_the_old_session(garmin_login: Login, store: Path) -> None:
    """The library prefers tokens from GARMINTOKENS to the password it was given."""
    write_tokens(store)
    assert cli.main(["login"]) == 0
    assert garmin_login.tokenstore_variable is None
    assert json.loads((store / "garmin_tokens.json").read_text())["di_token"] == "new-token"


def test_login_with_a_code_allows_a_typo(
    garmin_login: Login, store: Path, typed: list[str]
) -> None:
    garmin_login.needs_code = True
    typed += ["000000", " 123456 "]
    assert cli.main(["login"]) == 0
    assert garmin_login.seen[1:] == [({"state": 1}, "000000"), ({"state": 1}, "123456")]
    assert (store / "garmin_tokens.json").is_file()


def test_login_gives_up_after_three_codes(
    garmin_login: Login, store: Path, typed: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    garmin_login.needs_code = True
    typed += ["1", "2", "3", "4"]
    assert cli.main(["login"]) == 1
    assert len(garmin_login.seen) == 4
    assert "did not accept" in capsys.readouterr().err
    assert list(store.iterdir()) == []


@pytest.mark.usefixtures("typed")
@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (GarminConnectAuthenticationError("401"), "did not accept this email"),
        (GarminConnectTooManyRequestsError("429"), "Wait at least 15 minutes"),
        (GarminConnectConnectionError("no route to host"), "no route to host"),
    ],
)
def test_failed_login_keeps_the_old_session(
    garmin_login: Login,
    store: Path,
    capsys: pytest.CaptureFixture[str],
    failure: Exception,
    message: str,
) -> None:
    before = write_tokens(store).read_text()
    garmin_login.failure = failure
    assert cli.main(["login"]) == 1
    assert message in capsys.readouterr().err
    assert (store / "garmin_tokens.json").read_text() == before


@pytest.mark.usefixtures("typed")
def test_a_session_that_cannot_be_saved_is_an_error(
    garmin_login: Login, store: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    garmin_login.saveable = False
    assert cli.main(["login"]) == 1
    assert "cannot be saved" in capsys.readouterr().err
    assert list(store.iterdir()) == []


@pytest.mark.usefixtures("typed")
def test_an_unusable_folder_is_noticed_before_asking_for_a_password(
    garmin_login: Login,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "file").write_text("")
    monkeypatch.setenv("GARMINTOKENS", str(tmp_path / "file" / "store"))
    monkeypatch.setattr("getpass.getpass", lambda _: pytest.fail("asked for a password"))

    assert cli.main(["login"]) == 1

    assert "cannot be saved in" in capsys.readouterr().err
    assert garmin_login.seen == []


def test_login_needs_a_terminal(
    garmin_login: Login,
    store: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """So that an assistant with a shell cannot pipe a password into it."""
    monkeypatch.setattr("sys.stdin.isatty", lambda: False, raising=False)
    assert cli.main(["login"]) == 1
    assert "yourself in a terminal" in capsys.readouterr().err
    assert garmin_login.seen == []


def test_logout_deletes_only_the_session(store: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_tokens(store)
    (store / "other.txt").write_text("mine")
    assert cli.main(["logout"]) == 0
    assert [item.name for item in store.iterdir()] == ["other.txt"]
    assert cli.main(["logout"]) == 0
    assert "no saved session" in capsys.readouterr().out


def test_status(store: Path, fake: FakeGarmin, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["status"]) == 1
    assert "no saved session" in capsys.readouterr().err

    write_tokens(store)
    fake.on("GET", "/userprofile-service/socialProfile", {"displayName": "x", "fullName": "Me"})
    assert cli.main(["status"]) == 0
    assert "connected as Me" in capsys.readouterr().out

    fake.on("GET", "/userprofile-service/socialProfile", Reply(401))
    assert cli.main(["status"]) == 1
    assert "no longer accepts it" in capsys.readouterr().err


def test_bad_settings_are_reported_without_a_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GARMIN_MCP_ACCESS", "everything")
    assert cli.main([]) == 1
    assert capsys.readouterr().err == (
        "garmin-mcp: GARMIN_MCP_ACCESS must be read, write or full\n"
    )
