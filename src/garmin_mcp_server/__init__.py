"""Model Context Protocol server for Garmin Connect."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("garmin-mcp-server")
except PackageNotFoundError:  # running from a checkout that was not installed
    __version__ = "2.0.0"
