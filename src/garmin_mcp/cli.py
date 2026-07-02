"""Command-line entry point for the garmin-mcp server."""

from __future__ import annotations

import argparse
import logging
import sys

from . import __version__


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="garmin-mcp",
        description="MCP server for Garmin Connect health and fitness data.",
    )
    parser.add_argument("--version", action="version", version=f"garmin-mcp {__version__}")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http", "sse"],
        default="stdio",
        help="MCP transport (default: stdio)",
    )
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind host")
    parser.add_argument("--port", type=int, default=8000, help="HTTP bind port")
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity (default: INFO)",
    )

    subparsers = parser.add_subparsers(dest="command")
    login = subparsers.add_parser(
        "login",
        help="Log in to Garmin Connect interactively (supports MFA) and "
        "store reusable OAuth tokens.",
    )
    login.add_argument("--email", help="Garmin Connect account email")
    return parser


def _login(email: str | None) -> int:
    from garminconnect import GarminConnectAuthenticationError

    from .auth import interactive_login, token_store

    try:
        name = interactive_login(email)
    except (GarminConnectAuthenticationError, ValueError) as exc:
        print(f"Login failed: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nLogin cancelled.", file=sys.stderr)
        return 130
    print(f"Logged in as {name}. Tokens stored at {token_store()}.")
    print("The MCP server will now authenticate automatically.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    # stderr keeps stdout clean for the stdio MCP transport
    logging.basicConfig(
        level=args.log_level,
        stream=sys.stderr,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )

    if args.command == "login":
        return _login(args.email)

    from .server import create_server

    server = create_server(host=args.host, port=args.port)
    server.run(transport=args.transport)
    return 0


if __name__ == "__main__":
    sys.exit(main())
