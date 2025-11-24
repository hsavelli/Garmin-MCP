#!/usr/bin/env python3
"""
Garmin MCP Server - Enhanced Version
Provides comprehensive access to Garmin Connect health and fitness data.
"""

import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from garminconnect import Garmin, GarminConnectConnectionError, GarminConnectTooManyRequestsError, GarminConnectAuthenticationError
from mcp.server import Server
from mcp.server.models import InitializationOptions
from mcp.server.stdio import stdio_server
from mcp.types import (
    Resource,
    Tool,
    TextContent
)
from pydantic import AnyUrl

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("garmin-mcp")

# Create the server instance
server = Server("garmin-mcp")

# Global Garmin client instance
garmin_client: Optional[Garmin] = None

# ==================== AUTHENTICATION HELPER ====================

async def authenticate(email: str, password: str) -> bool:
    """Authenticate with Garmin Connect"""
    global garmin_client
    try:
        garmin_client = Garmin(email, password)
        await asyncio.get_running_loop().run_in_executor(None, garmin_client.login)
        logger.info("Successfully authenticated with Garmin Connect")
        return True
    except GarminConnectAuthenticationError:
        logger.error("Authentication failed - check credentials")
        return False
    except Exception as e:
        logger.error(f"Authentication error: {e}")
        return False

# ==================== RESOURCE HANDLERS ====================

@server.list_resources()
async def handle_list_resources() -> List[Resource]:
    """List available Garmin data resources"""
    return [
        # Activity Resources
        Resource(
            uri=AnyUrl("garmin://activities/recent"),
            name="Recent Activities",
            description="Your recent Garmin activities (last 10)",
            mimeType="application/json"
        ),
        Resource(
            uri=AnyUrl("garmin://activities/last"),
            name="Last Activity",
            description="Your most recent activity with full details",
            mimeType="application/json"
        ),
        # Daily Stats
        Resource(
            uri=AnyUrl("garmin://stats/daily"),
            name="Daily Stats",
            description="Today's activity statistics (steps, calories, distance)",
            mimeType="application/json"
        ),
        # Health Resources
        Resource(
            uri=AnyUrl("garmin://health/heart-rate"),
            name="Heart Rate Data",
            description="Today's heart rate measurements",
            mimeType="application/json"
        ),
        Resource(
            uri=AnyUrl("garmin://health/resting-heart-rate"),
            name="Resting Heart Rate",
            description="Resting heart rate data",
            mimeType="application/json"
        ),
        Resource(
            uri=AnyUrl("garmin://health/hrv"),
            name="Heart Rate Variability",
            description="HRV status and measurements",
            mimeType="application/json"
        ),
        Resource(
            uri=AnyUrl("garmin://health/sleep"),
            name="Sleep Data",
            description="Last night's sleep tracking data",
            mimeType="application/json"
        ),
        Resource(
            uri=AnyUrl("garmin://health/stress"),
            name="Stress Data",
            description="Today's stress level measurements",
            mimeType="application/json"
        ),
        Resource(
            uri=AnyUrl("garmin://health/body-composition"),
            name="Body Composition",
            description="Weight, body fat, and body composition data",
            mimeType="application/json"
        ),
        Resource(
            uri=AnyUrl("garmin://health/respiration"),
            name="Respiration Data",
            description="Respiration rate measurements",
            mimeType="application/json"
        ),
        Resource(
            uri=AnyUrl("garmin://health/spo2"),
            name="SpO2 Data",
            description="Blood oxygen saturation levels",
            mimeType="application/json"
        ),
        Resource(
            uri=AnyUrl("garmin://health/hydration"),
            name="Hydration Data",
            description="Daily hydration intake tracking",
            mimeType="application/json"
        ),
        # Fitness Resources
        Resource(
            uri=AnyUrl("garmin://fitness/training-status"),
            name="Training Status",
            description="Current training status and readiness",
            mimeType="application/json"
        ),
        Resource(
            uri=AnyUrl("garmin://fitness/max-metrics"),
            name="Max Metrics",
            description="VO2 Max, fitness age, and performance metrics",
            mimeType="application/json"
        ),
        Resource(
            uri=AnyUrl("garmin://fitness/personal-records"),
            name="Personal Records",
            description="Your personal bests and records",
            mimeType="application/json"
        ),
        # Goals and Badges
        Resource(
            uri=AnyUrl("garmin://goals/active"),
            name="Active Goals",
            description="Your current active goals",
            mimeType="application/json"
        ),
        Resource(
            uri=AnyUrl("garmin://badges/earned"),
            name="Earned Badges",
            description="Badges and achievements you've earned",
            mimeType="application/json"
        ),
        # Device Resources
        Resource(
            uri=AnyUrl("garmin://device/info"),
            name="Device Information",
            description="Connected Garmin device details",
            mimeType="application/json"
        ),
        Resource(
            uri=AnyUrl("garmin://device/solar"),
            name="Solar Intensity",
            description="Solar charging data (for compatible devices)",
            mimeType="application/json"
        )
    ]

@server.read_resource()
async def handle_read_resource(uri: AnyUrl) -> str:
    """Read data from a specific Garmin resource"""
    if not garmin_client:
        raise Exception("Not authenticated with Garmin Connect. Use the authenticate_garmin tool first.")

    uri_str = str(uri)

    try:
        # Activity resources
        if uri_str == "garmin://activities/recent":
            data = await get_recent_activities()
        elif uri_str == "garmin://activities/last":
            data = await get_last_activity()
        # Daily stats
        elif uri_str == "garmin://stats/daily":
            data = await get_daily_stats()
        # Health resources
        elif uri_str == "garmin://health/heart-rate":
            data = await get_heart_rate_data()
        elif uri_str == "garmin://health/resting-heart-rate":
            data = await get_resting_heart_rate()
        elif uri_str == "garmin://health/hrv":
            data = await get_hrv_data()
        elif uri_str == "garmin://health/sleep":
            data = await get_sleep_data()
        elif uri_str == "garmin://health/stress":
            data = await get_stress_data()
        elif uri_str == "garmin://health/body-composition":
            data = await get_body_composition()
        elif uri_str == "garmin://health/respiration":
            data = await get_respiration_data()
        elif uri_str == "garmin://health/spo2":
            data = await get_spo2_data()
        elif uri_str == "garmin://health/hydration":
            data = await get_hydration_data()
        # Fitness resources
        elif uri_str == "garmin://fitness/training-status":
            data = await get_training_status()
        elif uri_str == "garmin://fitness/max-metrics":
            data = await get_max_metrics()
        elif uri_str == "garmin://fitness/personal-records":
            data = await get_personal_records()
        # Goals and badges
        elif uri_str == "garmin://goals/active":
            data = await get_active_goals()
        elif uri_str == "garmin://badges/earned":
            data = await get_earned_badges()
        # Device resources
        elif uri_str == "garmin://device/info":
            data = await get_device_info()
        elif uri_str == "garmin://device/solar":
            data = await get_solar_data()
        else:
            raise ValueError(f"Unknown resource: {uri_str}")

        return json.dumps(data, indent=2, default=str)

    except Exception as e:
        logger.error(f"Error reading resource {uri_str}: {e}")
        raise

# ==================== TOOL HANDLERS ====================

@server.list_tools()
async def handle_list_tools() -> List[Tool]:
    """List available tools"""
    return [
        # Authentication
        Tool(
            name="authenticate_garmin",
            description="Authenticate with Garmin Connect using email and password. Required before accessing any data.",
            inputSchema={
                "type": "object",
                "properties": {
                    "email": {"type": "string", "description": "Garmin Connect email"},
                    "password": {"type": "string", "description": "Garmin Connect password"}
                },
                "required": ["email", "password"]
            }
        ),
        # Activity Tools
        Tool(
            name="list_activities",
            description="List activities with optional filtering by count and activity type",
            inputSchema={
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Number of activities to return (default: 10, max: 100)", "default": 10},
                    "activity_type": {"type": "string", "description": "Filter by activity type (running, cycling, swimming, walking, hiking, strength, yoga)", "enum": ["running", "cycling", "swimming", "walking", "hiking", "strength", "yoga"]},
                    "start_date": {"type": "string", "description": "Filter activities after this date (YYYY-MM-DD)"},
                    "end_date": {"type": "string", "description": "Filter activities before this date (YYYY-MM-DD)"}
                },
                "required": []
            }
        ),
        Tool(
            name="get_activity_details",
            description="Get detailed information about a specific activity including GPS data, splits, and metrics",
            inputSchema={
                "type": "object",
                "properties": {
                    "activity_id": {"type": "string", "description": "Activity ID (can be found from list_activities)"}
                },
                "required": ["activity_id"]
            }
        ),
        Tool(
            name="get_activity_splits",
            description="Get split times and pace data for an activity",
            inputSchema={
                "type": "object",
                "properties": {
                    "activity_id": {"type": "string", "description": "Activity ID"}
                },
                "required": ["activity_id"]
            }
        ),
        Tool(
            name="get_activity_hr_zones",
            description="Get heart rate zone data for an activity",
            inputSchema={
                "type": "object",
                "properties": {
                    "activity_id": {"type": "string", "description": "Activity ID"}
                },
                "required": ["activity_id"]
            }
        ),
        # Stats Tools
        Tool(
            name="get_stats_range",
            description="Get daily statistics for a date range",
            inputSchema={
                "type": "object",
                "properties": {
                    "start_date": {"type": "string", "description": "Start date (YYYY-MM-DD)"},
                    "end_date": {"type": "string", "description": "End date (YYYY-MM-DD)"}
                },
                "required": ["start_date", "end_date"]
            }
        ),
        Tool(
            name="get_steps_data",
            description="Get detailed steps data for a specific date",
            inputSchema={
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "Date (YYYY-MM-DD), defaults to today"}
                },
                "required": []
            }
        ),
        # Health Tools
        Tool(
            name="get_health_data_range",
            description="Get health data (sleep, stress, heart rate) for a date range",
            inputSchema={
                "type": "object",
                "properties": {
                    "data_type": {"type": "string", "description": "Type of health data", "enum": ["sleep", "stress", "heart_rate", "hrv", "spo2", "respiration"]},
                    "start_date": {"type": "string", "description": "Start date (YYYY-MM-DD)"},
                    "end_date": {"type": "string", "description": "End date (YYYY-MM-DD)"}
                },
                "required": ["data_type", "start_date", "end_date"]
            }
        ),
        Tool(
            name="log_weight",
            description="Log a weight measurement",
            inputSchema={
                "type": "object",
                "properties": {
                    "weight": {"type": "number", "description": "Weight value"},
                    "unit": {"type": "string", "description": "Weight unit (kg or lbs)", "enum": ["kg", "lbs"], "default": "kg"}
                },
                "required": ["weight"]
            }
        ),
        Tool(
            name="log_hydration",
            description="Log water/hydration intake",
            inputSchema={
                "type": "object",
                "properties": {
                    "amount_ml": {"type": "number", "description": "Amount of water in milliliters"}
                },
                "required": ["amount_ml"]
            }
        ),
        # Workout Tools
        Tool(
            name="get_workouts",
            description="Get scheduled workouts",
            inputSchema={
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Number of workouts to return", "default": 10}
                },
                "required": []
            }
        ),
        # Device Tools
        Tool(
            name="get_device_settings",
            description="Get settings for a specific device",
            inputSchema={
                "type": "object",
                "properties": {
                    "device_id": {"type": "string", "description": "Device ID (from device info)"}
                },
                "required": ["device_id"]
            }
        )
    ]

@server.call_tool()
async def handle_call_tool(name: str, arguments: Dict[str, Any]) -> List[TextContent]:
    """Execute a tool"""
    try:
        # Authentication
        if name == "authenticate_garmin":
            success = await authenticate(arguments["email"], arguments["password"])
            return [TextContent(
                type="text",
                text=f"Authentication {'successful' if success else 'failed'}"
            )]

        # Check authentication for all other tools
        if not garmin_client:
            return [TextContent(type="text", text="Not authenticated. Please use authenticate_garmin first.")]

        # Activity Tools
        if name == "list_activities":
            limit = min(arguments.get("limit", 10), 100)
            activity_type = arguments.get("activity_type")
            start_date = arguments.get("start_date")
            end_date = arguments.get("end_date")

            activities = await _run_sync(garmin_client.get_activities, 0, limit)

            # Filter by activity type if specified
            if activity_type:
                activities = [a for a in activities if activity_type.lower() in a.get("activityType", {}).get("typeKey", "").lower()]

            # Filter by date range if specified
            def parse_activity_date(activity: Dict) -> Optional[datetime]:
                """Safely parse activity start date"""
                start_time = activity.get("startTimeLocal")
                if not start_time or len(start_time) < 10:
                    return None
                try:
                    return datetime.strptime(start_time[:10], "%Y-%m-%d")
                except ValueError:
                    return None

            if start_date:
                start_dt = datetime.strptime(start_date, "%Y-%m-%d")
                activities = [a for a in activities if (d := parse_activity_date(a)) and d >= start_dt]
            if end_date:
                end_dt = datetime.strptime(end_date, "%Y-%m-%d")
                activities = [a for a in activities if (d := parse_activity_date(a)) and d <= end_dt]

            # Return summarized activity list
            summary = []
            for a in activities:
                summary.append({
                    "id": a.get("activityId"),
                    "name": a.get("activityName"),
                    "type": a.get("activityType", {}).get("typeKey"),
                    "date": a.get("startTimeLocal"),
                    "duration_minutes": round(a.get("duration", 0) / 60, 1),
                    "distance_km": round(a.get("distance", 0) / 1000, 2) if a.get("distance") else None,
                    "calories": a.get("calories"),
                    "avg_hr": a.get("averageHR")
                })

            return [TextContent(
                type="text",
                text=json.dumps(summary, indent=2, default=str)
            )]

        elif name == "get_activity_details":
            activity_id = arguments["activity_id"]
            details = await _run_sync(garmin_client.get_activity, activity_id)
            return [TextContent(
                type="text",
                text=json.dumps(details, indent=2, default=str)
            )]

        elif name == "get_activity_splits":
            activity_id = arguments["activity_id"]
            splits = await _run_sync(garmin_client.get_activity_splits, activity_id)
            return [TextContent(
                type="text",
                text=json.dumps(splits, indent=2, default=str)
            )]

        elif name == "get_activity_hr_zones":
            activity_id = arguments["activity_id"]
            hr_zones = await _run_sync(garmin_client.get_activity_hr_in_timezones, activity_id)
            return [TextContent(
                type="text",
                text=json.dumps(hr_zones, indent=2, default=str)
            )]

        # Stats Tools
        elif name == "get_stats_range":
            start_date = datetime.strptime(arguments["start_date"], "%Y-%m-%d").date()
            end_date = datetime.strptime(arguments["end_date"], "%Y-%m-%d").date()

            # Collect stats for each day in range
            stats_list = []
            current_date = start_date
            while current_date <= end_date:
                day_stats = await _run_sync(garmin_client.get_stats, current_date.isoformat())
                if day_stats:
                    day_stats["date"] = current_date.isoformat()
                    stats_list.append(day_stats)
                current_date += timedelta(days=1)

            return [TextContent(
                type="text",
                text=json.dumps(stats_list, indent=2, default=str)
            )]

        elif name == "get_steps_data":
            date_str = arguments.get("date", datetime.now().date().isoformat())
            steps = await _run_sync(garmin_client.get_steps_data, date_str)
            return [TextContent(
                type="text",
                text=json.dumps(steps, indent=2, default=str)
            )]

        # Health Tools
        elif name == "get_health_data_range":
            data_type = arguments["data_type"]
            start_date = arguments["start_date"]
            end_date = arguments["end_date"]

            data_fetchers = {
                "sleep": garmin_client.get_sleep_data,
                "stress": garmin_client.get_stress_data,
                "heart_rate": garmin_client.get_heart_rates,
                "hrv": garmin_client.get_hrv_data,
                "spo2": garmin_client.get_spo2_data,
                "respiration": garmin_client.get_respiration_data
            }

            fetcher = data_fetchers.get(data_type)
            if not fetcher:
                return [TextContent(type="text", text=f"Unknown data type: {data_type}")]

            # Collect data for each day
            results = []
            current = datetime.strptime(start_date, "%Y-%m-%d").date()
            end = datetime.strptime(end_date, "%Y-%m-%d").date()
            while current <= end:
                day_data = await _run_sync(fetcher, current.isoformat())
                if day_data:
                    results.append({"date": current.isoformat(), "data": day_data})
                current += timedelta(days=1)

            return [TextContent(
                type="text",
                text=json.dumps(results, indent=2, default=str)
            )]

        elif name == "log_weight":
            weight = arguments["weight"]
            unit = arguments.get("unit", "kg")

            # Convert to grams (Garmin's internal unit)
            if unit == "lbs":
                weight_grams = int(weight * 453.592)
            else:
                weight_grams = int(weight * 1000)

            await _run_sync(lambda: garmin_client.add_body_composition(weight=weight_grams))
            return [TextContent(
                type="text",
                text=f"Weight logged: {weight} {unit}"
            )]

        elif name == "log_hydration":
            amount_ml = arguments["amount_ml"]
            today = datetime.now().date().isoformat()

            await _run_sync(lambda: garmin_client.add_hydration_data(amount_ml, today))
            return [TextContent(
                type="text",
                text=f"Hydration logged: {amount_ml}ml"
            )]

        # Workout Tools
        elif name == "get_workouts":
            limit = arguments.get("limit", 10)
            workouts = await _run_sync(garmin_client.get_workouts, 0, limit)
            return [TextContent(
                type="text",
                text=json.dumps(workouts, indent=2, default=str)
            )]

        # Device Tools
        elif name == "get_device_settings":
            device_id = arguments["device_id"]
            settings = await _run_sync(garmin_client.get_device_settings, device_id)
            return [TextContent(
                type="text",
                text=json.dumps(settings, indent=2, default=str)
            )]

        else:
            return [TextContent(type="text", text=f"Unknown tool: {name}")]

    except GarminConnectTooManyRequestsError:
        logger.warning("Rate limited by Garmin Connect API")
        return [TextContent(
            type="text",
            text="Rate limited by Garmin Connect. Please wait a few minutes before trying again."
        )]
    except GarminConnectConnectionError as e:
        logger.error(f"Connection error: {e}")
        return [TextContent(
            type="text",
            text="Failed to connect to Garmin Connect. Please check your internet connection and try again."
        )]
    except GarminConnectAuthenticationError:
        logger.error("Authentication expired or invalid")
        return [TextContent(
            type="text",
            text="Authentication expired. Please use authenticate_garmin to log in again."
        )]
    except Exception as e:
        logger.error(f"Tool execution error: {e}")
        return [TextContent(type="text", text=f"Error: {str(e)}")]

# ==================== DATA FETCHING HELPERS ====================

async def _run_sync(func, *args):
    """Helper to run synchronous garminconnect calls in executor"""
    return await asyncio.get_running_loop().run_in_executor(None, func, *args)

async def _run_sync_no_args(func):
    """Helper to run synchronous garminconnect calls without args"""
    return await asyncio.get_running_loop().run_in_executor(None, func)

# Activity helpers
async def get_recent_activities(limit: int = 10) -> List[Dict]:
    """Get recent activities with summary"""
    activities = await _run_sync(garmin_client.get_activities, 0, limit)
    return activities

async def get_last_activity() -> Dict:
    """Get the most recent activity with full details"""
    activities = await _run_sync(garmin_client.get_activities, 0, 1)
    if activities:
        activity_id = activities[0].get("activityId")
        return await _run_sync(garmin_client.get_activity, activity_id)
    return {}

# Daily stats helpers
async def get_daily_stats() -> Dict:
    """Get today's daily stats"""
    today = datetime.now().date()
    return await _run_sync(garmin_client.get_stats, today.isoformat())

# Health helpers
async def get_heart_rate_data() -> Dict:
    """Get today's heart rate data"""
    today = datetime.now().date()
    return await _run_sync(garmin_client.get_heart_rates, today.isoformat())

async def get_resting_heart_rate() -> Dict:
    """Get resting heart rate data"""
    today = datetime.now().date()
    return await _run_sync(garmin_client.get_rhr_day, today.isoformat())

async def get_hrv_data() -> Dict:
    """Get HRV status data"""
    today = datetime.now().date()
    return await _run_sync(garmin_client.get_hrv_data, today.isoformat())

async def get_sleep_data() -> Dict:
    """Get last night's sleep data"""
    today = datetime.now().date()
    return await _run_sync(garmin_client.get_sleep_data, today.isoformat())

async def get_stress_data() -> Dict:
    """Get today's stress data"""
    today = datetime.now().date()
    return await _run_sync(garmin_client.get_stress_data, today.isoformat())

async def get_body_composition() -> Dict:
    """Get body composition data"""
    today = datetime.now().date()
    end_date = today
    start_date = today - timedelta(days=30)
    return await _run_sync(garmin_client.get_body_composition, start_date.isoformat(), end_date.isoformat())

async def get_respiration_data() -> Dict:
    """Get respiration data"""
    today = datetime.now().date()
    return await _run_sync(garmin_client.get_respiration_data, today.isoformat())

async def get_spo2_data() -> Dict:
    """Get SpO2 (blood oxygen) data"""
    today = datetime.now().date()
    return await _run_sync(garmin_client.get_spo2_data, today.isoformat())

async def get_hydration_data() -> Dict:
    """Get hydration data"""
    today = datetime.now().date()
    return await _run_sync(garmin_client.get_hydration_data, today.isoformat())

# Fitness helpers
async def get_training_status() -> Dict:
    """Get training status and readiness"""
    return await _run_sync_no_args(garmin_client.get_training_status)

async def get_max_metrics() -> Dict:
    """Get max metrics (VO2 max, fitness age, etc.)"""
    return await _run_sync_no_args(garmin_client.get_max_metrics)

async def get_personal_records() -> Dict:
    """Get personal records"""
    return await _run_sync_no_args(garmin_client.get_personal_record)

# Goals and badges helpers
async def get_active_goals() -> Dict:
    """Get active goals"""
    return await _run_sync_no_args(garmin_client.get_goals)

async def get_earned_badges() -> Dict:
    """Get earned badges"""
    return await _run_sync_no_args(garmin_client.get_earned_badges)

# Device helpers
async def get_device_info() -> Dict:
    """Get device information"""
    devices = await _run_sync_no_args(garmin_client.get_devices)
    return {"devices": devices}

async def get_solar_data() -> Dict:
    """Get solar intensity data (for compatible devices)"""
    today = datetime.now().date()
    return await _run_sync(garmin_client.get_solar_data, today.isoformat())

# ==================== MAIN FUNCTION ====================

async def main():
    """Main entry point"""
    logger.info("Starting Garmin MCP Server...")
    
    async with stdio_server() as (read_stream, write_stream):
        logger.info("Stdio transport initialized")
        
        # Run the server
        await server.run(
            read_stream,
            write_stream,
            InitializationOptions(
                server_name="garmin-mcp",
                server_version="1.0.0",
                capabilities={}  # Server will populate based on registered handlers
            )
        )

if __name__ == "__main__":
    asyncio.run(main())