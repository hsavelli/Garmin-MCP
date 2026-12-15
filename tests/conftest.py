"""A fake Garmin Connect, placed below the real ``garminconnect`` library.

Only the network is faked. Tools are called through a real MCP client and the real library
builds every request, so the tests notice when a library method changes or a payload is wrong.
"""

import base64
import json
import os
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from anyio.from_thread import BlockingPortal, start_blocking_portal
from garminconnect import Garmin
from mcp import Client
from requests.adapters import HTTPAdapter

from garmin_mcp_server.client import GarminClient
from garmin_mcp_server.config import Access, Settings
from garmin_mcp_server.server import build_server

# 01:30 in UTC on the 11th is still the evening of the 10th for this user.
NOW = datetime(2026, 3, 11, 1, 30, tzinfo=UTC)
TODAY = "2026-03-10"
TIME_ZONE = "America/Los_Angeles"


@dataclass(frozen=True)
class Reply:
    """An answer that is more than a JSON body."""

    status: int = 200
    body: Any = None
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Request:
    method: str
    path: str
    query: dict[str, list[str]]
    body: Any
    authorization: str = ""

    def param(self, name: str) -> str | None:
        return self.query[name][0] if name in self.query else None


class FakeGarmin:
    """Answers by longest matching path prefix, and remembers what was asked."""

    def __init__(self) -> None:
        self.requests: list[Request] = []
        self.default: Any = Reply(404, {"message": "Not in this fake"})
        self.renewal: Any = Reply(400, {"error": "invalid_grant"})
        self.renewals = 0
        self._answers: dict[tuple[str, str], Any] = {}
        self.on("GET", "/userprofile-service/socialProfile", {"displayName": "abc-123"})
        self.on(
            "GET",
            "/userprofile-service/userprofile/user-settings",
            {"userData": {"measurementSystem": "metric", "weight": 71500.0, "height": 178.0}},
        )
        self.on(
            "GET",
            "/userprofile-service/userprofile/personal-information",
            {"timeZone": TIME_ZONE},
        )

    def on(self, method: str, path: str, answer: Any) -> None:
        """Set an answer: JSON, a ``Reply``, an exception, or a function of the request."""
        self._answers[method, path] = answer

    def asked(self, path: str, method: str | None = None) -> list[Request]:
        return [
            request
            for request in self.requests
            if request.path.startswith(path) and method in (None, request.method)
        ]

    def changes(self) -> list[Request]:
        return [request for request in self.requests if request.method != "GET"]

    def send(self, prepared: requests.PreparedRequest) -> requests.Response:
        url = urlsplit(prepared.url or "")
        raw = prepared.body
        try:
            body = json.loads(raw) if raw else None
        except (ValueError, TypeError):
            body = raw
        request = Request(
            prepared.method or "",
            url.path,
            parse_qs(url.query),
            body,
            str(prepared.headers.get("Authorization", "")),
        )
        self.requests.append(request)

        prefixes = [
            path
            for method, path in self._answers
            if method == request.method and request.path.startswith(path)
        ]
        answer = self._answers[request.method, max(prefixes, key=len)] if prefixes else self.default
        if callable(answer):
            answer = answer(request)
        if isinstance(answer, Exception):
            raise answer
        reply = answer if isinstance(answer, Reply) else Reply(body=answer)

        return _response(reply, prepared.url or "")

    def renew(self, url: str, **_: Any) -> requests.Response:
        """Answer a request to exchange the refresh token for a new access token."""
        self.renewals += 1
        if isinstance(self.renewal, Exception):
            raise self.renewal
        return _response(self.renewal, url)


def _response(reply: Reply, url: str) -> requests.Response:
    response = requests.Response()
    response.status_code = reply.status
    response.url = url
    response.headers.update(reply.headers)
    response._content = (
        reply.body if isinstance(reply.body, bytes) else json.dumps(reply.body).encode()
    )
    return response


def write_tokens(folder: Path, name: str = "first") -> Path:
    """Save a session that does not expire while the tests run."""

    def part(value: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

    token = f"{part({'alg': 'none'})}.{part({'exp': 4102444800, 'sub': name})}.signature"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "garmin_tokens.json"
    path.write_text(
        json.dumps({"di_token": token, "di_refresh_token": f"refresh-{name}", "di_client_id": "x"})
    )
    path.chmod(0o600)
    return path


class ToolFailed(Exception):
    """The tool answered with an error, as the model would see it."""


class Assistant:
    """What an AI assistant can do with the server."""

    def __init__(self, portal: BlockingPortal, client: Client) -> None:
        self._portal = portal
        self._client = client

    def call(self, tool: str, /, **arguments: Any) -> Any:
        result = self._portal.call(self._client.call_tool, tool, arguments)
        (content,) = result.content
        text = getattr(content, "text", "")
        if result.is_error:
            raise ToolFailed(text)
        return json.loads(text)

    def tools(self) -> dict[str, Any]:
        return {tool.name: tool for tool in self._portal.call(self._client.list_tools).tools}

    def resources(self) -> list[str]:
        return [str(item.uri) for item in self._portal.call(self._client.list_resources).resources]

    def read(self, uri: str) -> Any:
        (content,) = self._portal.call(self._client.read_resource, uri).contents
        return json.loads(getattr(content, "text", ""))


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    write_tokens(tmp_path / "tokens")
    return Settings(token_store=tmp_path / "tokens", export_dir=tmp_path / "exports")


@pytest.fixture(autouse=True)
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeGarmin:
    """Replace the network for every test, so none can reach the real Garmin."""
    garmin = FakeGarmin()

    def send(_self: HTTPAdapter, request: requests.PreparedRequest, **_: Any) -> requests.Response:
        return garmin.send(request)

    def no_login(*_: Any, **__: Any) -> None:
        raise AssertionError("a test tried to log in over the network")

    monkeypatch.setattr(HTTPAdapter, "send", send)
    monkeypatch.setattr("curl_cffi.requests.Session.request", no_login)
    monkeypatch.setattr("garminconnect.client.cffi_requests.post", garmin.renew)
    monkeypatch.setattr("time.sleep", lambda _: None)
    for name in [name for name in os.environ if name.startswith("GARMIN")]:
        monkeypatch.delenv(name)
    return garmin


@pytest.fixture
def frozen_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Garmin, "now", lambda api: NOW.astimezone(api._user_tzinfo()))


@pytest.fixture
def portal() -> Iterator[BlockingPortal]:
    with start_blocking_portal() as running:
        yield running


type Connect = Callable[..., Assistant]


@pytest.fixture
def connect(portal: BlockingPortal, settings: Settings, frozen_time: None) -> Iterator[Connect]:
    """Return a function that starts a server and connects an assistant to it."""
    with ExitStack() as stack:

        def start(access: Access = Access.FULL, **options: Any) -> Assistant:
            used = Settings(
                settings.token_store,
                settings.export_dir,
                access,
                settings.china,
                settings.log_level,
            )
            client = Client(build_server(GarminClient(used, **options)))
            return Assistant(portal, stack.enter_context(portal.wrap_async_context_manager(client)))

        yield start


@pytest.fixture
def assistant(connect: Connect) -> Assistant:
    return connect()
