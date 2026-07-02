"""End-to-end smoke test through a real in-memory MCP client session."""

import json

from mcp.shared.memory import create_connected_server_and_client_session
from mcp.types import TextResourceContents

from garmin_mcp.server import create_server


async def test_full_mcp_session(fake_garmin):
    server = create_server()

    # the initialize handshake must advertise every registered capability
    options = server._mcp_server.create_initialization_options()
    assert options.server_name == "garmin-mcp"
    assert options.capabilities.tools is not None
    assert options.capabilities.resources is not None
    assert options.capabilities.prompts is not None

    async with create_connected_server_and_client_session(server) as session:
        # tools advertise annotations and structured output
        tools = (await session.list_tools()).tools
        by_name = {tool.name: tool for tool in tools}
        assert by_name["get_daily_stats"].annotations.readOnlyHint is True
        assert by_name["log_weight"].annotations.readOnlyHint is False
        assert by_name["get_daily_stats"].outputSchema is not None
        assert "authenticate_garmin" not in by_name

        # structured tool call
        result = await session.call_tool("get_daily_stats", {"date": "2026-06-28"})
        assert not result.isError
        assert result.structuredContent["total_steps"] == 10500

        # invalid input surfaces as a tool error, not a crash
        bad = await session.call_tool(
            "get_stats_range",
            {"start_date": "2026-01-01", "end_date": "2026-12-31"},
        )
        assert bad.isError

        # resource template read
        content = await session.read_resource("garmin://sleep/2026-06-28")
        block = content.contents[0]
        assert isinstance(block, TextResourceContents)
        assert json.loads(block.text)["restingHeartRate"] == 51

        # prompts render
        prompts = (await session.list_prompts()).prompts
        assert {p.name for p in prompts} == {
            "weekly_training_report",
            "analyze_sleep_trends",
            "race_readiness",
        }
        prompt = await session.get_prompt(
            "race_readiness", {"race_date": "2026-09-01", "distance": "marathon"}
        )
        assert "marathon" in prompt.messages[0].content.text
