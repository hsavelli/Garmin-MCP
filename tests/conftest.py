"""Shared fixtures: a fake Garmin client with canned Garmin Connect payloads."""

from __future__ import annotations

from typing import Any

import pytest

from garmin_mcp import client as client_module

RAW_ACTIVITY_SUMMARY = {
    "activityId": 123456789,
    "activityName": "Morning Run",
    "activityType": {"typeKey": "running"},
    "startTimeLocal": "2026-06-28 07:01:00",
    "duration": 1800.0,
    "distance": 5000.0,
    "calories": 320,
    "averageHR": 152,
    "maxHR": 175,
    "elevationGain": 42.5,
    "averageSpeed": 2.78,
}

RAW_ACTIVITY_DETAILS = {
    "activityId": 123456789,
    "activityName": "Morning Run",
    "description": None,
    "locationName": "Springfield",
    "activityTypeDTO": {"typeKey": "running"},
    "summaryDTO": {"distance": 5000.0, "duration": 1800.0, "averageHR": 152},
    "splitSummaries": [],
    "metadataDTO": {"hugeBlob": "x" * 1000},
}

RAW_STATS = {
    "totalSteps": 10500,
    "dailyStepGoal": 8000,
    "totalDistanceMeters": 8200,
    "totalKilocalories": 2500,
    "activeKilocalories": 600,
    "floorsAscended": 12.0,
    "restingHeartRate": 52,
    "minHeartRate": 48,
    "maxHeartRate": 160,
    "averageStressLevel": 28,
    "maxStressLevel": 82,
    "bodyBatteryHighestValue": 90,
    "bodyBatteryLowestValue": 30,
    "moderateIntensityMinutes": 25,
    "vigorousIntensityMinutes": 15,
    "sleepingSeconds": 27000,
}

RAW_SLEEP = {
    "dailySleepDTO": {
        "sleepStartTimestampLocal": "2026-06-27T23:10:00.0",
        "sleepEndTimestampLocal": "2026-06-28T06:40:00.0",
        "sleepTimeSeconds": 25200,
        "deepSleepSeconds": 5400,
        "lightSleepSeconds": 12600,
        "remSleepSeconds": 5400,
        "awakeSleepSeconds": 1800,
        "averageSpO2Value": 95.0,
        "averageRespirationValue": 14.2,
        "avgSleepStress": 17.0,
        "sleepScores": {"overall": {"value": 82, "qualifierKey": "GOOD"}},
    },
    "restingHeartRate": 51,
    "avgOvernightHrv": 58.0,
    "sleepLevels": [{"big": "per-minute array"}] * 50,
    "sleepMovement": [{"big": "per-minute array"}] * 50,
}

RAW_HEART_RATE = {
    "restingHeartRate": 52,
    "minHeartRate": 48,
    "maxHeartRate": 161,
    "lastSevenDaysAvgRestingHeartRate": 53,
    "heartRateValues": [[1719800000000, 60]] * 500,
}


class FakeGarmin:
    """Stand-in for garminconnect.Garmin that records calls."""

    display_name = "tester"

    def __init__(self, responses: dict[str, Any] | None = None):
        self.calls: list[tuple[str, tuple, dict]] = []
        self.responses = {
            "get_activities": [RAW_ACTIVITY_SUMMARY],
            "get_activities_by_date": [RAW_ACTIVITY_SUMMARY],
            "get_activity": RAW_ACTIVITY_DETAILS,
            "get_activity_splits": {
                "activityId": 123456789,
                "lapDTOs": [
                    {
                        "lapIndex": 1,
                        "distance": 1000.0,
                        "duration": 360.0,
                        "averageHR": 150,
                        "extraNoise": "drop-me",
                    }
                ],
            },
            "get_activity_hr_in_timezones": [{"zoneNumber": 1, "secsInZone": 600}],
            "get_stats": RAW_STATS,
            "get_steps_data": [{"startGMT": "x", "steps": 120}],
            "get_sleep_data": RAW_SLEEP,
            "get_heart_rates": RAW_HEART_RATE,
            "get_stress_data": {"avgStressLevel": 30, "maxStressLevel": 90,
                                "stressValuesArray": [[0, 25]] * 400},
            "get_hrv_data": {"hrvSummary": {"weeklyAvg": 55},
                             "hrvReadings": [{"v": 1}] * 200},
            "get_spo2_data": {"averageSpO2": 95, "lowestSpO2": 89,
                              "spO2HourlyAverages": [[0, 95]] * 24},
            "get_respiration_data": {"avgSleepRespirationValue": 14.0,
                                     "respirationValuesArray": [[0, 14]] * 400},
            "get_hydration_data": {"valueInML": 1500, "goalInML": 2400},
            "get_body_composition": {"dateWeightList": []},
            "add_weigh_in": {"ok": True},
            "add_hydration_data": {"ok": True},
            "get_training_status": {"latestTrainingStatusData": {}},
            "get_training_readiness": [{"score": 75}],
            "get_max_metrics": [{"generic": {"vo2MaxValue": 51.0}}],
            "get_race_predictions": {"time5K": 1500},
            "get_personal_record": [{"typeId": 1, "value": 1500}],
            "get_goals": [{"goalType": "steps"}],
            "get_earned_badges": [
                {
                    "badgeId": 1,
                    "badgeKey": "step_10k",
                    "badgeName": "10k Steps",
                    "badgeEarnedDate": "2026-06-01",
                    "badgePoints": 1,
                    "uuid": "drop-me",
                }
            ],
            "get_workouts": [
                {
                    "workoutId": 42,
                    "workoutName": "Tempo",
                    "sportType": {"sportTypeKey": "running"},
                    "estimatedDurationInSecs": 3600,
                    "workoutSegments": ["huge"],
                }
            ],
            "get_devices": [
                {
                    "deviceId": 999,
                    "productDisplayName": "Forerunner 965",
                    "serialNumber": "SN1",
                    "hugeSettingsBlob": {"drop": "me"},
                }
            ],
            "get_device_settings": {"timeFormat": "24h"},
            "get_device_solar_data": [{"solarUtilization": 12}],
            "get_rhr_day": {"restingHeartRate": 52},
        }
        if responses:
            self.responses.update(responses)

    def __getattr__(self, name: str):
        if name not in self.responses:
            raise AttributeError(name)

        def method(*args: Any, **kwargs: Any) -> Any:
            self.calls.append((name, args, kwargs))
            value = self.responses[name]
            if isinstance(value, Exception):
                raise value
            return value

        return method

    def called(self, name: str) -> list[tuple[tuple, dict]]:
        return [(args, kwargs) for method, args, kwargs in self.calls if method == name]


@pytest.fixture
def fake_garmin():
    fake = FakeGarmin()
    client_module.set_client(fake)  # type: ignore[arg-type]
    yield fake
    client_module.set_client(None)
