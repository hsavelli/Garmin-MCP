"""The server as MCP clients run it: a separate process that talks over stdin and stdout."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from mcp import Client, StdioServerParameters

from garmin_mcp_server import __version__

ROOT = Path(__file__).parent.parent
SCRIPT = str(ROOT / "garmin_mcp.py")


def environment(tmp_path: Path, **extra: str) -> dict[str, str]:
    return {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "GARMINTOKENS": str(tmp_path / "none"),
        **extra,
    }


@pytest.mark.parametrize("command", [[SCRIPT], ["-m", "garmin_mcp_server"]])
def test_starts_and_answers(tmp_path: Path, portal: Any, command: list[str]) -> None:
    extra = {"PYTHONPATH": str(ROOT / "src")} if command[0] == "-m" else {}
    server = StdioServerParameters(
        command=sys.executable, args=command, env=environment(tmp_path, **extra)
    )

    async def talk() -> tuple[str, list[str], Any]:
        async with Client(server) as client:
            tools = await client.list_tools()
            result = await client.call_tool("get_daily_overview", {})
            assert client.server_info
            return client.server_info.version, [tool.name for tool in tools.tools], result

    version, tools, result = portal.call(talk)

    assert version == __version__
    assert "get_daily_overview" in tools
    assert "delete_item" not in tools
    assert result.is_error
    assert "Not connected to Garmin yet" in result.content[0].text


def test_stdout_only_carries_the_protocol(tmp_path: Path) -> None:
    """Anything else on stdout breaks the connection, even with debug logging on."""
    messages: list[dict[str, Any]] = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "get_gear", "arguments": {}},
        },
    ]
    with subprocess.Popen(
        [sys.executable, SCRIPT],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=environment(tmp_path, GARMIN_MCP_LOG_LEVEL="DEBUG"),
        text=True,
    ) as process:
        assert process.stdin
        assert process.stdout
        answers = []
        for message in messages:
            process.stdin.write(json.dumps(message) + "\n")
            process.stdin.flush()
            if "id" in message:
                answers.append(json.loads(process.stdout.readline()))
        process.stdin.close()
        rest = process.stdout.read()
        assert process.wait(10) == 0

    assert [answer["id"] for answer in answers] == [1, 2]
    assert rest == ""


def test_missing_dependencies_are_explained(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-S", "-E", SCRIPT],
        capture_output=True,
        text=True,
        env=environment(tmp_path),
        check=False,
    )
    assert done.returncode == 1
    assert "pip install -r" in done.stderr
    assert "Traceback" not in done.stderr
