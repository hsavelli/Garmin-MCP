"""Curated Pydantic output models.

Garmin Connect payloads are huge (per-minute sensor arrays, dozens of
metadata fields). Tools return these curated models as MCP structured output
so the interesting numbers reach the model without flooding its context.
Full-resolution raw payloads remain available via resources and the
``include_raw`` tool parameters.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


def _round(value: Any, digits: int = 2) -> float | None:
    return round(value, digits) if isinstance(value, (int, float)) else None


def _minutes(seconds: Any) -> float | None:
    return round(seconds / 60, 1) if isinstance(seconds, (int, float)) else None


class ActivitySummary(BaseModel):
    """Compact summary of a Garmin activity."""

    activity_id: int | None = Field(description="Garmin activity ID")
    name: str | None = Field(default=None, description="Activity name")
    activity_type: str | None = Field(default=None, description="Garmin type key")
    start_time_local: str | None = Field(default=None, description="Local start time")
    duration_minutes: float | None = None
    distance_km: float | None = None
    calories: float | None = None
    average_hr: float | None = None
    max_hr: float | None = None
    elevation_gain_m: float | None = None
    average_speed_kmh: float | None = None

    @classmethod
    def from_garmin(cls, raw: dict[str, Any]) -> ActivitySummary:
        duration = raw.get("duration")
        distance = raw.get("distance")
        speed = raw.get("averageSpeed")  # m/s
        return cls(
            activity_id=raw.get("activityId"),
            name=raw.get("activityName"),
            activity_type=(raw.get("activityType") or {}).get("typeKey"),
            start_time_local=raw.get("startTimeLocal"),
            duration_minutes=_minutes(duration),
            distance_km=_round(distance / 1000) if isinstance(distance, (int, float)) else None,
            calories=raw.get("calories"),
            average_hr=raw.get("averageHR"),
            max_hr=raw.get("maxHR"),
            elevation_gain_m=_round(raw.get("elevationGain"), 1),
            average_speed_kmh=_round(speed * 3.6) if isinstance(speed, (int, float)) else None,
        )


class DailyStats(BaseModel):
    """Curated daily wellness statistics for one date."""

    date: str
    total_steps: int | None = None
    daily_step_goal: int | None = None
    total_distance_km: float | None = None
    total_kilocalories: float | None = None
    active_kilocalories: float | None = None
    floors_ascended: float | None = None
    resting_heart_rate: int | None = None
    min_heart_rate: int | None = None
    max_heart_rate: int | None = None
    average_stress_level: int | None = None
    max_stress_level: int | None = None
    body_battery_highest: int | None = None
    body_battery_lowest: int | None = None
    moderate_intensity_minutes: int | None = None
    vigorous_intensity_minutes: int | None = None
    sleep_hours: float | None = None

    @classmethod
    def from_garmin(cls, raw: dict[str, Any], date: str) -> DailyStats:
        distance = raw.get("totalDistanceMeters")
        sleep_seconds = raw.get("sleepingSeconds")
        return cls(
            date=date,
            total_steps=raw.get("totalSteps"),
            daily_step_goal=raw.get("dailyStepGoal"),
            total_distance_km=(
                _round(distance / 1000) if isinstance(distance, (int, float)) else None
            ),
            total_kilocalories=raw.get("totalKilocalories"),
            active_kilocalories=raw.get("activeKilocalories"),
            floors_ascended=raw.get("floorsAscended"),
            resting_heart_rate=raw.get("restingHeartRate"),
            min_heart_rate=raw.get("minHeartRate"),
            max_heart_rate=raw.get("maxHeartRate"),
            average_stress_level=raw.get("averageStressLevel"),
            max_stress_level=raw.get("maxStressLevel"),
            body_battery_highest=raw.get("bodyBatteryHighestValue"),
            body_battery_lowest=raw.get("bodyBatteryLowestValue"),
            moderate_intensity_minutes=raw.get("moderateIntensityMinutes"),
            vigorous_intensity_minutes=raw.get("vigorousIntensityMinutes"),
            sleep_hours=(
                round(sleep_seconds / 3600, 2)
                if isinstance(sleep_seconds, (int, float))
                else None
            ),
        )


class SleepSummary(BaseModel):
    """Curated sleep summary for one night."""

    date: str
    sleep_start_local: str | None = None
    sleep_end_local: str | None = None
    duration_hours: float | None = None
    deep_minutes: float | None = None
    light_minutes: float | None = None
    rem_minutes: float | None = None
    awake_minutes: float | None = None
    sleep_score: int | None = None
    sleep_score_quality: str | None = None
    average_spo2: float | None = None
    average_respiration: float | None = None
    average_stress: float | None = None
    resting_heart_rate: int | None = None
    average_overnight_hrv: float | None = None

    @classmethod
    def from_garmin(cls, raw: dict[str, Any], date: str) -> SleepSummary:
        dto = raw.get("dailySleepDTO") or {}
        scores = dto.get("sleepScores") or {}
        overall = scores.get("overall") or {}
        return cls(
            date=date,
            sleep_start_local=dto.get("sleepStartTimestampLocal"),
            sleep_end_local=dto.get("sleepEndTimestampLocal"),
            duration_hours=(
                round(dto["sleepTimeSeconds"] / 3600, 2)
                if isinstance(dto.get("sleepTimeSeconds"), (int, float))
                else None
            ),
            deep_minutes=_minutes(dto.get("deepSleepSeconds")),
            light_minutes=_minutes(dto.get("lightSleepSeconds")),
            rem_minutes=_minutes(dto.get("remSleepSeconds")),
            awake_minutes=_minutes(dto.get("awakeSleepSeconds")),
            sleep_score=overall.get("value"),
            sleep_score_quality=overall.get("qualifierKey"),
            average_spo2=dto.get("averageSpO2Value"),
            average_respiration=dto.get("averageRespirationValue"),
            average_stress=dto.get("avgSleepStress"),
            resting_heart_rate=raw.get("restingHeartRate"),
            average_overnight_hrv=raw.get("avgOvernightHrv"),
        )
