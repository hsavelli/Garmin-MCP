"""MCP prompts: reusable analysis workflows over the Garmin tools."""

from __future__ import annotations

from datetime import date, timedelta

from mcp.server.fastmcp import FastMCP

from .dates import parse_date


def register(mcp: FastMCP) -> None:
    @mcp.prompt(title="Weekly training report")
    def weekly_training_report(end_date: str = "today") -> str:
        """Build a coach-style report of the last 7 days of training."""
        end = parse_date(end_date, "end_date")
        start = end - timedelta(days=6)
        return (
            f"Create a weekly training report for {start.isoformat()} through "
            f"{end.isoformat()}.\n\n"
            "1. Call list_activities with that date range for the week's sessions.\n"
            "2. Call get_stats_range for daily load context (steps, calories, "
            "stress, body battery, sleep hours).\n"
            "3. Call get_training_status and get_training_readiness for "
            f"{end.isoformat()}.\n\n"
            "Then write the report: total volume by sport (time and distance), "
            "hardest and best sessions, load and recovery balance, and 2-3 "
            "specific recommendations for next week. Use tables where they "
            "help. Flag anything unusual (missing days, HR spikes, poor "
            "sleep before hard sessions)."
        )

    @mcp.prompt(title="Analyze sleep trends")
    def analyze_sleep_trends(days: int = 14) -> str:
        """Analyze recent sleep quality and its drivers."""
        days = max(2, min(int(days), 31))
        end = date.today()
        start = end - timedelta(days=days - 1)
        return (
            f"Analyze my sleep from {start.isoformat()} through {end.isoformat()}.\n\n"
            "1. Call get_health_data_range with data_type='sleep' for that range.\n"
            "2. Call get_stats_range for the same range to correlate with "
            "daily stress, body battery, and activity.\n\n"
            "Report: average duration vs. the 7-9h guideline, sleep stage "
            "balance (deep/REM percentages), score trend, night-to-night "
            "consistency of bed/wake times, and correlations with stress or "
            "training days. Finish with the 2-3 highest-impact changes I "
            "should make, grounded in the data."
        )

    @mcp.prompt(title="Race readiness check")
    def race_readiness(race_date: str, distance: str = "half marathon") -> str:
        """Assess readiness for an upcoming race."""
        race = parse_date(race_date, "race_date")
        start = date.today() - timedelta(days=27)
        return (
            f"Assess my readiness for a {distance} on {race.isoformat()}.\n\n"
            "1. Call get_race_predictions for current predicted times.\n"
            "2. Call get_training_status and get_training_readiness for today.\n"
            "3. Call get_max_metrics for VO2 max trend.\n"
            f"4. Call list_activities from {start.isoformat()} to today to "
            "review the last four training weeks (volume, long sessions, "
            "intensity).\n\n"
            "Report: predicted finish time and realistic goal ranges "
            "(conservative/target/stretch), whether recent volume supports "
            f"the {distance}, taper advice given the days remaining, and any "
            "red flags (rising resting HR, poor readiness, insufficient long "
            "sessions)."
        )
