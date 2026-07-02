import pytest
from garminconnect import (
    GarminConnectAuthenticationError,
    GarminConnectTooManyRequestsError,
)
from mcp.server.fastmcp.exceptions import ToolError

from garmin_mcp import client as client_module
from garmin_mcp.client import call


async def test_rate_limit_maps_to_actionable_error(fake_garmin):
    fake_garmin.responses["get_stats"] = GarminConnectTooManyRequestsError("429")
    with pytest.raises(ToolError, match="rate limit"):
        await call("get_stats", "2026-06-28")


async def test_auth_error_resets_client_for_relogin(fake_garmin):
    fake_garmin.responses["get_stats"] = GarminConnectAuthenticationError("expired")
    with pytest.raises(ToolError, match="re-authenticate"):
        await call("get_stats", "2026-06-28")
    assert client_module._client is None


async def test_library_validation_errors_surface(fake_garmin):
    fake_garmin.responses["add_weigh_in"] = ValueError("weight must be positive")
    with pytest.raises(ToolError, match="weight must be positive"):
        await call("add_weigh_in", weight=-1, unitKey="kg")
