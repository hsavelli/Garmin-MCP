"""Logging to stderr. stdout carries the MCP protocol and must never be written to."""

import logging
import sys


class _NoTracebacks(logging.Filter):
    """Drop tracebacks from third-party records.

    The library logs a full traceback for every failed request, and those lines end up
    in the MCP client's log files. The failure itself is reported through the tool.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name.startswith(("garminconnect", "urllib3")):
            record.exc_info = None
            record.exc_text = None
        return True


def configure(level: str) -> None:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    if level != "DEBUG":
        handler.addFilter(_NoTracebacks())
    logging.basicConfig(level=level, handlers=[handler], force=True)
    # urllib3 logs full request URLs at DEBUG, and login URLs carry one-time tickets.
    logging.getLogger("urllib3").setLevel(logging.WARNING)
