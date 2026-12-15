"""Registers tools with the right annotations, access level and error handling."""

import logging
from collections.abc import Awaitable, Callable
from functools import wraps
from typing import Annotated, Any
from uuid import UUID

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from .client import GarminClient
from .config import Access
from .errors import GarminMcpError, InvalidRequestError
from .shaping import to_json

logger = logging.getLogger(__name__)

_UNEXPECTED = (
    "Unexpected problem: Garmin's answer or this server was not as expected. Trying again will "
    "not help. If this was a change, check whether it was saved. The details are in the server's "
    "log; they can be reported at https://github.com/hsavelli/Garmin-MCP/issues"
)

type ToolFunction = Callable[..., Awaitable[Any]]

_DATE = r"^(today|yesterday|\d{4}-\d{2}-\d{2})$"
Day = Annotated[
    str, Field(pattern=_DATE, description="Date as YYYY-MM-DD, or 'today' or 'yesterday'")
]
StartDate = Annotated[
    str | None,
    Field(pattern=_DATE, description="First day, as YYYY-MM-DD, 'today' or 'yesterday'"),
]
EndDate = Annotated[
    str | None,
    Field(pattern=_DATE, description="Last day, as YYYY-MM-DD. Defaults to today"),
]
LocalTime = Annotated[
    str | None,
    Field(
        pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$",
        description="Local date and time as YYYY-MM-DDTHH:MM. Defaults to now",
    ),
]
ItemId = Annotated[int, Field(gt=0)]
Limit = Annotated[int, Field(ge=1, le=100, description="How many to return")]
Offset = Annotated[int, Field(ge=0, description="How many to skip; see next_offset in the result")]


def gear_ids(value: str) -> tuple[str, str]:
    """Return a gear id as Garmin's newer addresses write it, and as the older ones do."""
    try:
        uuid = UUID(value)
    except ValueError:
        raise InvalidRequestError(f"{value!r} is not a uuid from get_gear") from None
    return str(uuid), uuid.hex


class Toolbox:
    """Decorators for adding tools to a server.

    A tool above the configured access level is never registered, so the model cannot see
    it, let alone call it.
    """

    def __init__(self, server: MCPServer, garmin: GarminClient) -> None:
        self._server = server
        self.garmin = garmin

    def read(self, title: str) -> Callable[[ToolFunction], ToolFunction]:
        """A tool that only looks things up."""
        return self._tool(
            Access.READ,
            ToolAnnotations(
                title=title, read_only_hint=True, idempotent_hint=True, open_world_hint=True
            ),
        )

    def write(
        self, title: str, *, repeatable: bool = False
    ) -> Callable[[ToolFunction], ToolFunction]:
        """A tool that adds or edits data. ``repeatable``: calling it twice changes nothing."""
        return self._tool(
            Access.WRITE,
            ToolAnnotations(
                title=title,
                read_only_hint=False,
                destructive_hint=False,
                idempotent_hint=repeatable,
                open_world_hint=True,
            ),
        )

    def destroy(self, title: str) -> Callable[[ToolFunction], ToolFunction]:
        """A tool that deletes or overwrites data for good."""
        return self._tool(
            Access.FULL,
            ToolAnnotations(
                title=title,
                read_only_hint=False,
                destructive_hint=True,
                idempotent_hint=True,
                open_world_hint=True,
            ),
        )

    def _tool(
        self, needed: Access, annotations: ToolAnnotations
    ) -> Callable[[ToolFunction], ToolFunction]:
        def register(fn: ToolFunction) -> ToolFunction:
            if self.garmin.settings.access < needed:
                return fn

            @wraps(fn)
            async def tool(*args: Any, **kwargs: Any) -> str:
                try:
                    return to_json(await fn(*args, **kwargs))
                except GarminMcpError as exc:
                    raise ToolError(str(exc)) from exc
                except Exception as exc:
                    logger.exception("Unexpected problem in the tool %s", fn.__name__)
                    raise ToolError(_UNEXPECTED) from exc

            self._server.add_tool(
                tool, title=annotations.title, annotations=annotations, structured_output=False
            )
            return fn

        return register
