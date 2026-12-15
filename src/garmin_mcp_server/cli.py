"""Command line: run the server, or log in and out of Garmin Connect."""

import argparse
import getpass
import os
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

from garminconnect import (
    Garmin,
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)

from . import __version__, logs
from .client import GarminClient, open_session, token_file
from .config import ConfigError, Settings
from .errors import GarminMcpError, LoginRequiredError, translate
from .server import build_server

MFA_ATTEMPTS = 3


class CommandError(Exception):
    """A failure to show to the user as is."""


def serve(settings: Settings) -> None:
    """Run the MCP server on stdin and stdout."""
    if sys.stdin.isatty():
        # An MCP client never connects a terminal, so this is someone trying it by hand.
        print(
            "This is an MCP server: an MCP client such as Claude starts it. Press Ctrl+C to stop.\n"
            "To connect your Garmin account, run the same command with: login",
            file=sys.stderr,
        )
    build_server(GarminClient(settings)).run("stdio")


def login(settings: Settings) -> None:
    """Log in to Garmin Connect and save the session."""
    if not sys.stdin.isatty():
        raise CommandError("Run login yourself in a terminal: it asks for your password.")
    _check_writable(token_file(settings).parent)  # before asking for a password
    # The library would resume the old session from here instead of logging in.
    os.environ.pop("GARMINTOKENS", None)

    email = input("Garmin Connect email: ").strip()
    password = getpass.getpass("Password (not shown, not stored): ")
    if not email or not password:
        raise CommandError("Both an email and a password are needed.")

    api = Garmin(email, password, is_cn=settings.china, return_on_mfa=True)
    print("Logging in...")
    try:
        status, state = api.login()
        if status == "needs_mfa":
            _enter_code(lambda code: api.resume_login(state, code))
    except GarminConnectTooManyRequestsError:
        raise CommandError(
            "Garmin is blocking logins from here for now. Wait at least 15 minutes: every further "
            "attempt can make it last longer."
        ) from None
    except GarminConnectAuthenticationError:
        raise CommandError("Garmin did not accept this email, password or code.") from None
    except GarminConnectConnectionError as exc:
        raise CommandError(f"Could not log in: {exc}") from None
    finally:
        api.password = None

    if not api.client.di_token:
        raise CommandError(
            "Garmin accepted the login but gave out a session that cannot be saved. Try again in "
            "a few minutes."
        )
    api.client.dump(str(settings.token_store))
    print(f"Connected as {api.get_full_name() or 'your Garmin account'}.")
    print(f"The session is saved in {token_file(settings)}. Keep that file private.")
    print("Restart your MCP client if it was already running and asked for a login.")


def _check_writable(folder: Path) -> None:
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=folder):
            pass
    except OSError as exc:
        raise CommandError(
            f"The session cannot be saved in {folder}: {exc.strerror}. Choose another folder with "
            "GARMINTOKENS."
        ) from None


def _enter_code(resume: Callable[[str], object]) -> None:
    for attempt in range(1, MFA_ATTEMPTS + 1):
        code = input("Verification code from Garmin (email, text or app): ").strip()
        try:
            resume(code)
        except GarminConnectAuthenticationError:
            if attempt == MFA_ATTEMPTS:
                raise
            print("That code was not accepted. Try again.")
        else:
            return


def logout(settings: Settings) -> None:
    """Delete the saved session."""
    path = token_file(settings)
    if not path.is_file():
        print("There is no saved session.")
        return
    path.unlink()
    print(f"Deleted {path}.")
    print("Garmin itself does not cancel the session: change your password if it may have leaked.")


def status(settings: Settings) -> None:
    """Check the saved session."""
    print(f"Version:  {__version__}")
    print(f"Session:  {token_file(settings)}")
    print(f"Access:   {settings.access.name.lower()}")
    print(f"Exports:  {settings.export_dir}")
    try:
        api = open_session(settings)
    except Exception as exc:
        error = translate(exc)
        if isinstance(error, LoginRequiredError):
            raise CommandError(
                "Not connected: there is no saved session, or Garmin no longer accepts it. Run "
                "the same command with login instead of status."
            ) from exc
        if isinstance(error, GarminMcpError):
            raise error from exc
        raise
    print(f"Garmin:   connected as {api.get_full_name() or 'unknown'}")


_COMMANDS: dict[str, Callable[[Settings], None]] = {
    "serve": serve,
    "login": login,
    "logout": logout,
    "status": status,
}


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="garmin-mcp", description="MCP server for Garmin Connect."
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "command",
        nargs="?",
        default="serve",
        choices=list(_COMMANDS),
        help="serve (default) runs the server; login, logout and status manage the Garmin session",
    )
    command = _COMMANDS[parser.parse_args(arguments).command]
    try:
        settings = Settings.from_env()
        logs.configure(settings.log_level)
        command(settings)
    except (CommandError, ConfigError, GarminMcpError) as exc:
        print(f"garmin-mcp: {exc}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print(file=sys.stderr)
        return 130
    return 0
