"""Device tools."""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from ..client import call
from . import READ_ONLY, parse_date_arg, pick

_DEVICE_KEYS = (
    "deviceId",
    "productDisplayName",
    "displayName",
    "serialNumber",
    "currentFirmwareVersion",
    "lastSyncTime",
)


async def get_devices(include_raw: bool = False) -> list[dict[str, Any]]:
    """List registered Garmin devices as compact summaries."""
    raw = await call("get_devices") or []
    if include_raw:
        return raw
    return [pick(device, _DEVICE_KEYS) for device in raw]


async def get_device_settings(device_id: str) -> Any:
    """Get the full settings payload for one device (from get_devices)."""
    return await call("get_device_settings", device_id)


async def get_device_solar_data(device_id: str, date: str | None = None) -> Any:
    """Get solar charging intensity for a solar-capable device on a date.
    Defaults to today."""
    day = parse_date_arg(date)
    return await call("get_device_solar_data", device_id, day.isoformat())


def register(mcp: FastMCP) -> None:
    mcp.tool(annotations=READ_ONLY, title="List devices")(get_devices)
    mcp.tool(annotations=READ_ONLY, title="Get device settings")(get_device_settings)
    mcp.tool(annotations=READ_ONLY, title="Get solar charging data")(get_device_solar_data)
