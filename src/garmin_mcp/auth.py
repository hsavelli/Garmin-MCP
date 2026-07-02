"""Garmin Connect authentication.

Credentials never pass through the LLM conversation. The server authenticates
from, in order of preference:

1. A garth OAuth token store on disk (``GARMINTOKENS`` env var or
   ``~/.garminconnect``). Garmin OAuth tokens stay valid for roughly a year,
   so after one interactive ``garmin-mcp login`` no credentials are needed.
2. ``GARMIN_EMAIL`` / ``GARMIN_PASSWORD`` environment variables, set in the
   MCP client's server configuration. Tokens are persisted to the store on
   first successful login, so the password stops being needed afterwards.

Accounts with MFA enabled must use ``garmin-mcp login`` once, because the MFA
code has to be entered interactively.
"""

from __future__ import annotations

import getpass
import logging
import os
from pathlib import Path

from garminconnect import Garmin, GarminConnectAuthenticationError

logger = logging.getLogger(__name__)

DEFAULT_TOKENSTORE = "~/.garminconnect"

SETUP_HELP = (
    "Garmin Connect authentication is not configured. Either run "
    "`garmin-mcp login` once in a terminal to store OAuth tokens (required "
    "for MFA-enabled accounts), or set the GARMIN_EMAIL and GARMIN_PASSWORD "
    "environment variables in your MCP client's server configuration. "
    "Tokens are stored at GARMINTOKENS (default ~/.garminconnect)."
)


class AuthenticationSetupError(Exception):
    """Raised when the server cannot authenticate without user setup."""


def token_store() -> str:
    """Path of the garth OAuth token store."""
    return os.environ.get("GARMINTOKENS") or DEFAULT_TOKENSTORE


def _has_stored_tokens() -> bool:
    path = Path(token_store()).expanduser()
    return path.is_dir() and any(path.iterdir())


def _is_cn() -> bool:
    return os.environ.get("GARMIN_IS_CN", "").strip().lower() in {"1", "true", "yes"}


def _server_mfa_prompt() -> str:
    # Inside a running MCP server there is no terminal to type an MFA code
    # into; garth would otherwise block on stdin (which is the MCP transport).
    raise AuthenticationSetupError(
        "This Garmin account requires an MFA code, which cannot be entered "
        "through the MCP server. Run `garmin-mcp login` once in a terminal "
        "to complete MFA and store reusable OAuth tokens."
    )


def create_client() -> Garmin:
    """Authenticate and return a ready Garmin client (blocking).

    Raises AuthenticationSetupError with actionable instructions when
    authentication is impossible without user action.
    """
    email = os.environ.get("GARMIN_EMAIL")
    password = os.environ.get("GARMIN_PASSWORD")
    store = token_store()

    if not _has_stored_tokens() and not (email and password):
        raise AuthenticationSetupError(SETUP_HELP)

    client = Garmin(
        email=email,
        password=password,
        is_cn=_is_cn(),
        prompt_mfa=_server_mfa_prompt,
    )
    try:
        client.login(store)
    except AuthenticationSetupError:
        raise
    except GarminConnectAuthenticationError as exc:
        raise AuthenticationSetupError(
            f"Garmin Connect authentication failed: {exc}. {SETUP_HELP}"
        ) from exc
    logger.info("Authenticated with Garmin Connect as %s", client.display_name)
    return client


def interactive_login(email: str | None = None) -> str:
    """Interactive credential + MFA login for the `garmin-mcp login` command.

    Persists OAuth tokens to the token store and returns the display name.
    """
    email = email or os.environ.get("GARMIN_EMAIL") or input("Garmin Connect email: ")
    password = os.environ.get("GARMIN_PASSWORD") or getpass.getpass(
        "Garmin Connect password (not stored, used once to obtain tokens): "
    )
    client = Garmin(
        email=email,
        password=password,
        is_cn=_is_cn(),
        prompt_mfa=lambda: input("MFA code: "),
    )
    client.login(token_store())
    return client.display_name or email
