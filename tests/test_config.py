"""Settings from the environment."""

from pathlib import Path

import pytest

from garmin_mcp_server.config import Access, ConfigError, Settings


def test_defaults() -> None:
    settings = Settings.from_env({})
    assert settings.token_store == Path.home() / ".garminconnect"
    assert settings.export_dir == Path.home() / "garmin-exports"
    assert settings.access is Access.WRITE
    assert settings.china is False
    assert settings.log_level == "WARNING"


def test_everything_can_be_set() -> None:
    settings = Settings.from_env(
        {
            "GARMINTOKENS": "~/tokens",
            "GARMIN_MCP_EXPORT_DIR": "/exports",
            "GARMIN_MCP_ACCESS": " Read ",
            "GARMIN_IS_CN": "yes",
            "GARMIN_MCP_LOG_LEVEL": "debug",
        }
    )
    assert settings == Settings(
        Path.home() / "tokens", Path("/exports"), Access.READ, True, "DEBUG"
    )


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("GARMIN_MCP_ACCESS", "admin"),
        ("GARMIN_IS_CN", "maybe"),
        ("GARMIN_MCP_LOG_LEVEL", "loud"),
    ],
)
def test_a_typo_stops_the_server(name: str, value: str) -> None:
    """Falling back silently could give more access than was intended."""
    with pytest.raises(ConfigError, match=name):
        Settings.from_env({name: value})


def test_inline_tokens_are_refused_without_repeating_them() -> None:
    with pytest.raises(ConfigError) as caught:
        Settings.from_env({"GARMINTOKENS": '{"di_token": "secret-token"}'})
    assert "secret-token" not in str(caught.value)
