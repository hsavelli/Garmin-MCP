"""Settings, read once from environment variables."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from typing import Literal

DEFAULT_TOKEN_STORE = "~/.garminconnect"  # noqa: S105 - a path, not a secret
DEFAULT_EXPORT_DIR = "~/garmin-exports"
type LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
LOG_LEVELS: tuple[LogLevel, ...] = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"", "0", "false", "no", "off"}


class ConfigError(ValueError):
    """An environment variable holds a value this server cannot use."""


class Access(IntEnum):
    """How much the AI assistant may do. Each level includes the ones before it."""

    READ = 1  # look things up
    WRITE = 2  # also add and edit data
    FULL = 3  # also delete and overwrite data


@dataclass(frozen=True)
class Settings:
    token_store: Path
    export_dir: Path
    access: Access = Access.WRITE
    china: bool = False
    log_level: LogLevel = "WARNING"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env
        return cls(
            token_store=_token_store(env),
            export_dir=Path(
                env.get("GARMIN_MCP_EXPORT_DIR", "").strip() or DEFAULT_EXPORT_DIR
            ).expanduser(),
            access=_access(env),
            china=_flag(env, "GARMIN_IS_CN"),
            log_level=_log_level(env),
        )


def _token_store(env: Mapping[str, str]) -> Path:
    value = env.get("GARMINTOKENS", "").strip() or DEFAULT_TOKEN_STORE
    if value.startswith(("{", "[")):
        # Never echo the value: inline token JSON is a credential.
        raise ConfigError(
            "GARMINTOKENS must be a folder or file path. Inline token JSON is not supported, "
            "because refreshed tokens could not be saved."
        )
    return Path(value).expanduser()


def _access(env: Mapping[str, str]) -> Access:
    value = env.get("GARMIN_MCP_ACCESS", "").strip().upper() or "WRITE"
    try:
        return Access[value]
    except KeyError:
        raise ConfigError("GARMIN_MCP_ACCESS must be read, write or full") from None


def _log_level(env: Mapping[str, str]) -> LogLevel:
    value = env.get("GARMIN_MCP_LOG_LEVEL", "").strip().upper() or "WARNING"
    for level in LOG_LEVELS:
        if value == level:
            return level
    raise ConfigError(f"GARMIN_MCP_LOG_LEVEL must be one of {', '.join(LOG_LEVELS)}")


def _flag(env: Mapping[str, str], name: str) -> bool:
    value = env.get(name, "").strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ConfigError(f"{name} must be true or false")
