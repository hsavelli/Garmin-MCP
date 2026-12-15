#!/usr/bin/env python3
"""Run the Garmin MCP server from a checkout: ``python garmin_mcp.py [login|logout|status]``.

The server itself is the package in ``src/garmin_mcp_server``. This file keeps the command
that existing MCP client configurations use, and has to run on old Python versions far
enough to explain what is wrong.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    if sys.version_info < (3, 12):
        sys.exit(
            "garmin-mcp needs Python 3.12 or newer, because the Garmin library does. "
            "This is Python {}.{} ({}).".format(*sys.version_info[:2], sys.executable)
        )
    sys.path.insert(0, os.path.join(HERE, "src"))
    try:
        from garmin_mcp_server.cli import main as run
    except ImportError as exc:
        sys.exit(
            "garmin-mcp could not load its dependencies ({}). Install them with:\n"
            "  {} -m pip install -r {}".format(
                exc, sys.executable, os.path.join(HERE, "requirements.txt")
            )
        )
    return run()


if __name__ == "__main__":
    sys.exit(main())
