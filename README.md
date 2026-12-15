# Garmin MCP Server

Lets an AI assistant such as Claude read your Garmin Connect data, log things for you, and build
workouts for your watch, through the [Model Context Protocol](https://modelcontextprotocol.io/).

> "How did I sleep this week compared to last month?"
> "Am I recovered enough for intervals today?"
> "Make a 5 x 1 km workout at 4:20–4:30 pace and put it on my watch for Thursday."

It runs on your own computer. You log in once, in a terminal. **Your password never goes through
the chat or the AI model.**

## Install

You need Python 3.12 or newer.

### With uv (recommended)

[uv](https://docs.astral.sh/uv/) installs the exact dependency versions this server is tested with.

```bash
git clone https://github.com/hsavelli/Garmin-MCP.git
cd Garmin-MCP
uv run --locked --no-dev garmin-mcp login
```

Then add the server to your MCP client. For Claude Desktop, edit `claude_desktop_config.json`
(Settings > Developer > Edit Config):

```json
{
  "mcpServers": {
    "garmin": {
      "command": "uv",
      "args": [
        "--directory", "/path/to/Garmin-MCP",
        "run", "--locked", "--no-dev", "garmin-mcp"
      ]
    }
  }
}
```

For Claude Code:

```bash
claude mcp add garmin -- uv --directory /path/to/Garmin-MCP run --locked --no-dev garmin-mcp
```

### With pip

```bash
git clone https://github.com/hsavelli/Garmin-MCP.git
cd Garmin-MCP
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt        # Windows: .venv\Scripts\pip
.venv/bin/python garmin_mcp.py login             # Windows: .venv\Scripts\python
```

In the client configuration, use the full path of that Python as `command` and the full path of
`garmin_mcp.py` as the only entry in `args`.

### Managing the login

Add one of these words to the command that starts the server:

| Command | What it does |
| --- | --- |
| `login` | Asks for your email, password and, if you use it, the two-step verification code. Saves the session. |
| `status` | Checks whether the saved session still works, and shows the settings in use. |
| `logout` | Deletes the saved session from this computer. |

## Settings

Set these as environment variables, for example under `"env"` in the client configuration. A value
that is not understood stops the server instead of being ignored.

| Variable | Default | Meaning |
| --- | --- | --- |
| `GARMIN_MCP_ACCESS` | `write` | `read`: only look things up. `write`: also add and edit. `full`: also delete and overwrite. |
| `GARMIN_MCP_EXPORT_DIR` | `~/garmin-exports` | Where exported activity files are saved. |
| `GARMINTOKENS` | `~/.garminconnect` | Folder of the saved session. |
| `GARMIN_IS_CN` | `false` | `true` for accounts on garmin.cn. |
| `GARMIN_MCP_LOG_LEVEL` | `WARNING` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`. Logs go to stderr. |

## Tools

Tools above your access level are not offered to the assistant at all.

**Health** (read)

| Tool | Returns |
| --- | --- |
| `get_daily_overview` | One day at a glance: activity, heart rate, stress, Body Battery, sleep, HRV, training readiness |
| `get_day_details` | One kind of data through a day: sleep, naps, heart rate, HRV, stress, respiration, SpO2, steps, jet lag and more |
| `get_health_data_range` | A value per day for up to a year: 21 kinds, including sleep scores, resting heart rate, weight, blood pressure, ECG and glucose |
| `get_womens_health` | Menstrual cycle and pregnancy tracking |

**Training** (read)

| Tool | Returns |
| --- | --- |
| `get_training_overview` | Training status, load, readiness, VO2 max, race predictions |
| `get_training_data_range` | The history of 19 metrics for up to a year, including endurance and hill score, FTP, power curve, lactate threshold, running tolerance and running economy. A year of training readiness is too much for one answer and has to be read in parts |
| `get_profile`, `get_one_rep_maxes` | Body measurements, heart rate and power zones, strength maxes |

**Activities**

| Tool | Access | What it does |
| --- | --- | --- |
| `list_activities` | read | Finds activities by date, type and name in your whole history |
| `get_activity_details` | read | Totals, plus splits, zones, weather, exercise sets, gear and more on request |
| `get_activity_timeseries` | read | Samples recorded during an activity |
| `get_activity_totals` | read | Sums per type, week, month or year |
| `export_activity` | write | Saves a GPX, TCX, KML, CSV or original FIT file |
| `update_activity`, `create_manual_activity`, `set_activity_gear` | write | Edits or adds activities, links gear |

**Workouts and planning**

| Tool | Access | What it does |
| --- | --- | --- |
| `get_workouts`, `get_workout`, `get_calendar`, `get_training_plans` | read | Your workout library, calendar, races and plans, including Garmin Coach |
| `find_exercises` | read | Searches Garmin's catalog of strength exercises |
| `create_workout` | write | Builds running, cycling, strength, cardio and HIIT workouts with repeats and targets |
| `schedule_workout`, `reschedule_workout`, `send_workout_to_device` | write | Puts workouts on the calendar or the watch |
| `replace_workout` | full | Overwrites a saved workout |

**Logging**

| Tool | Access | What it does |
| --- | --- | --- |
| `get_nutrition`, `search_foods`, `get_lifestyle_log` | read | Food log, food database (also by barcode), habits |
| `log_weight`, `log_hydration`, `log_blood_pressure` | write | Adds a measurement |
| `log_food`, `quick_add_food`, `log_lifestyle_behavior` | write | Adds food or a habit |

**Other**

| Tool | Access | What it does |
| --- | --- | --- |
| `get_connection_status` | read | Whether Garmin can be reached and when the watch last synced |
| `get_devices`, `get_gear`, `get_achievements`, `get_golf` | read | Devices, shoes and bikes, records, badges, goals, challenges, golf rounds |
| `delete_item` | full | Deletes an activity, workout, calendar entry, weigh-in, blood pressure reading or food |

There are also 19 resources, such as `garmin://stats/daily` and `garmin://health/sleep`, for clients
that let you attach data to a chat.

Much of this needs a watch that measures it. What your device or account does not have is reported
as unavailable.

## Security and privacy

- **No passwords in chat.** No tool accepts one. `login` asks for it in your terminal, uses it once and
  does not store it.
- **The saved session is a key to your Garmin account.** It is not encrypted. On macOS and
  Linux only your user can read the file. Do not share it or put it in a synced folder. `logout`
  deletes it, but does not cancel the session at Garmin, so change your password if the file may have
  leaked.
- **What the assistant reads is sent to its AI provider.** That is how it can answer. Account numbers
  are removed from all results, and coordinates are left out unless the assistant asks for them,
  because many activities start at home. Place names in activity titles remain, and exported files
  contain the full route.
- **Deleting is off** until you set `GARMIN_MCP_ACCESS=full`. Use `read` if you only want answers.
- **Text in your data is not trusted.** The assistant is told to treat names and notes as data, not
  as instructions. No such rule is watertight, so keep tool approval on in your client.
- The server only talks to Garmin, has no telemetry, and stores nothing except the session and the
  files you export.

## Reliability

- Garmin's rate limits pause all requests for a while. Retrying makes them last longer.
- Failed lookups are retried. A change that Garmin does not confirm is not: the assistant is told to
  check whether it was saved, so that nothing is recorded twice.
- A renewed session is saved, so you should rarely have to log in again. Several clients can share it.
- "Today" follows the time zone in your Garmin profile, or that of your computer while Garmin does
  not say.
- A short outage while the session is being renewed is not mistaken for a lost login.

## Upgrading from version 1

1. Install Python 3.12 or newer, and the dependencies as described above.
2. Run the server once with `login`.
3. Consider changing your Garmin password. Version 1 could only log in with a password typed into the
   chat, so it is in your chat history.
4. Your client configuration can stay the same if it starts `garmin_mcp.py` with a Python that has
   the new dependencies.

| Version 1 | Version 2 |
| --- | --- |
| `authenticate_garmin` | Removed. Use `login` in a terminal |
| `get_stats_range` | `get_health_data_range` with `daily_summary` |
| `get_steps_data` | `get_day_details` with `steps` |
| `get_activity_splits`, `get_activity_hr_zones` | `get_activity_details`, which includes both by default |
| `get_device_settings` | `get_devices` with a `device_id` |

## Troubleshooting

| Problem | What to do |
| --- | --- |
| "Not connected to Garmin yet" or "did not accept the saved session" | Run `login` again. |
| "Garmin is blocking logins from here" | Wait at least 15 minutes. VPNs and cloud servers are blocked more often. |
| Today's data is missing | Sync the watch with the Garmin Connect app, then ask again. |
| The client says the server failed to start | Run the same command in a terminal. It says what is wrong. |
| It works in a terminal but not in the client | Use the full path of `uv` as `command` (`which uv`, or `where uv` on Windows). |
| Something else | Set `GARMIN_MCP_LOG_LEVEL=INFO` and look in your client's MCP log. |

## Development

```bash
uv run pytest            # runs the real library against a fake Garmin; needs no account
uv run ruff format . && uv run ruff check . && uv run mypy
```

The code is in `src/garmin_mcp_server`: `tools/` defines what the assistant sees, `client.py` the
shared session, `shaping.py` what is removed from results. `tests/test_contract.py` calls every tool,
so it fails when a new version of the Garmin library no longer fits.

To update the dependencies:

```bash
uv lock --upgrade
uv export --locked --quiet --no-dev --no-emit-project --output-file requirements.txt
```

## Disclaimer

This project is not affiliated with or endorsed by Garmin. It uses the unofficial
[garminconnect](https://github.com/cyberjunky/python-garminconnect) library, so it can stop working
when Garmin changes something. The numbers are estimates from a consumer device, not medical advice.

MIT license, see [LICENSE](LICENSE).
