# Garmin MCP Server

A [Model Context Protocol](https://modelcontextprotocol.io/) server for Garmin Connect. It gives AI assistants (Claude Desktop, Claude Code, and any other MCP client) safe, structured access to your Garmin health and fitness data: activities, sleep, heart rate, HRV, stress, SpO2, respiration, hydration, body composition, training status and readiness, VO2 max, race predictions, goals, badges, and devices.

## Highlights

- **Credentials never touch the conversation.** Authentication uses environment variables or stored OAuth tokens — there is no "log in" tool, so your password is never typed into a chat.
- **MFA support** via a one-time interactive `garmin-mcp login` that stores reusable OAuth tokens (valid for about a year).
- **Curated, structured output.** Tools return compact typed summaries (with JSON output schemas) sized for model context; full-resolution raw payloads are available as MCP resources.
- **Modern MCP.** Built on FastMCP with tool annotations (read-only hints), resource templates, prompts, and both stdio and HTTP transports.

## Installation

With [uv](https://docs.astral.sh/uv/) (recommended — no install step needed, see config below):

```bash
uvx garmin-mcp --version
```

Or with pip:

```bash
pip install garmin-mcp
```

From source:

```bash
git clone https://github.com/hsavelli/Garmin-MCP.git
cd Garmin-MCP
pip install -e .
```

## Authentication

Pick one of two setups. In both cases OAuth tokens are persisted to `~/.garminconnect` (override with the `GARMINTOKENS` env var), so login happens rarely.

**Option A — one-time interactive login (required for MFA accounts):**

```bash
garmin-mcp login          # or: uvx garmin-mcp login
```

You'll be prompted for your email, password, and MFA code if enabled. Tokens are stored; the server then authenticates automatically and your password is never needed again.

**Option B — environment variables (accounts without MFA):**

Set `GARMIN_EMAIL` and `GARMIN_PASSWORD` in the MCP server configuration (see below). On first run the server logs in, stores tokens, and subsequent runs use the tokens.

For Garmin China accounts, also set `GARMIN_IS_CN=true`.

## Configuration

### Claude Desktop

**macOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
**Windows**: `%APPDATA%\Claude\claude_desktop_config.json`

```json
{
  "mcpServers": {
    "garmin": {
      "command": "uvx",
      "args": ["garmin-mcp"]
    }
  }
}
```

If you used Option B instead of `garmin-mcp login`, add your credentials:

```json
{
  "mcpServers": {
    "garmin": {
      "command": "uvx",
      "args": ["garmin-mcp"],
      "env": {
        "GARMIN_EMAIL": "you@example.com",
        "GARMIN_PASSWORD": "your-password"
      }
    }
  }
}
```

### Claude Code

```bash
claude mcp add garmin -- uvx garmin-mcp
```

### HTTP transport

For remote MCP clients:

```bash
garmin-mcp --transport streamable-http --host 127.0.0.1 --port 8000
```

## Tools

All read tools are annotated read-only. Dates use `YYYY-MM-DD` and generally accept `today`/`yesterday`, defaulting to today. Range tools accept at most 31 days per call.

**Activities**
| Tool | Description |
|---|---|
| `list_activities` | Compact activity summaries; server-side date-range and type filtering |
| `get_activity_details` | Curated details for one activity (`include_raw` for the full payload) |
| `get_activity_splits` | Per-lap splits (`include_raw` available) |
| `get_activity_hr_zones` | Time in each HR zone for an activity |

**Daily stats**
| Tool | Description |
|---|---|
| `get_daily_stats` | Steps, calories, HR, stress, body battery, intensity minutes, sleep hours |
| `get_stats_range` | Daily stats for each day in a range |
| `get_steps_data` | Intraday steps in 15-minute buckets |

**Health**
| Tool | Description |
|---|---|
| `get_sleep` | Sleep summary: duration, stages, score, SpO2, respiration, HRV |
| `get_health_data_range` | Daily summaries of sleep / stress / heart_rate / hrv / spo2 / respiration / hydration |
| `get_body_composition` | Weight and body composition entries for a range |
| `log_weight` | Log a weight measurement (kg or lbs) |
| `log_hydration` | Log water intake in ml |

**Fitness**
| Tool | Description |
|---|---|
| `get_training_status` | Training status, load, recovery |
| `get_training_readiness` | Readiness score and contributing factors |
| `get_max_metrics` | VO2 max, fitness age, acclimation |
| `get_race_predictions` | Predicted 5K/10K/half/marathon times |
| `get_personal_records` | Personal bests |
| `get_goals` | Goals by status (active/future/past) |
| `get_earned_badges` | Earned badges |
| `get_workouts` | Saved workouts |

**Devices**
| Tool | Description |
|---|---|
| `get_devices` | Registered devices |
| `get_device_settings` | Full settings for one device |
| `get_device_solar_data` | Solar charging data (solar-capable devices) |

## Resources

Resources expose **full-resolution raw payloads** (per-minute sensor arrays and all), complementing the curated tools. Date parameters accept `YYYY-MM-DD`, `today`, or `yesterday`.

- `garmin://activities/recent`, `garmin://activity/{activity_id}`, `garmin://activity/{activity_id}/splits`
- `garmin://stats/{date}`, `garmin://steps/{date}`
- `garmin://sleep/{date}`, `garmin://heart-rate/{date}`, `garmin://resting-heart-rate/{date}`, `garmin://hrv/{date}`, `garmin://stress/{date}`, `garmin://spo2/{date}`, `garmin://respiration/{date}`, `garmin://hydration/{date}`, `garmin://body-composition/{date}`
- `garmin://training-status/{date}`, `garmin://training-readiness/{date}`, `garmin://max-metrics/{date}`
- `garmin://devices`, `garmin://personal-records`, `garmin://goals/active`, `garmin://badges`

## Prompts

- `weekly_training_report` — coach-style report of the last 7 days
- `analyze_sleep_trends` — sleep quality analysis with stress/training correlations
- `race_readiness` — readiness assessment and goal-time ranges for an upcoming race

## Example interactions

```
"How did I sleep this week, and what should I change?"
"Show my runs from March and how my pace trended."
"Am I ready for my half marathon on September 1st?"
"Log that I weighed 74.2 kg this morning."
```

## Security notes

- Your Garmin password is read from the environment or entered once in your terminal during `garmin-mcp login` — it is never sent through the AI conversation and never stored by this server.
- OAuth tokens are stored locally at `~/.garminconnect` (or `$GARMINTOKENS`) with the same trust level as the Garmin mobile app's session.
- All data is fetched on demand from Garmin Connect; nothing is cached or persisted by the server.

## Development

```bash
pip install -e ".[dev]"
ruff check .
pytest
```

Project layout:

```
src/garmin_mcp/
  cli.py         # entry point: server + `garmin-mcp login`
  auth.py        # token store / env credential authentication
  client.py      # async wrapper around garminconnect with error mapping
  models.py      # curated Pydantic output models
  server.py      # FastMCP assembly
  tools/         # tool implementations by domain
  resources.py   # raw-payload resources and templates
  prompts.py     # analysis prompts
tests/           # pytest suite with a mocked Garmin client
```

## Troubleshooting

- **"authentication is not configured"** — run `garmin-mcp login` once, or set `GARMIN_EMAIL`/`GARMIN_PASSWORD` in the server config.
- **MFA account fails with env credentials** — MFA requires the interactive `garmin-mcp login` (the code must be typed into a terminal).
- **Rate limited** — Garmin throttles aggressively; wait a few minutes and prefer ranges ≤31 days.
- **Tokens went stale** (Garmin invalidates them after ~1 year or a password change) — re-run `garmin-mcp login`.

## Disclaimer

This project is not affiliated with, endorsed by, or sponsored by Garmin Ltd. It uses the unofficial [garminconnect](https://github.com/cyberjunky/python-garminconnect) library. Use at your own discretion.

## License

MIT — see [LICENSE](LICENSE).
