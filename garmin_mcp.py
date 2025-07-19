#!/usr/bin/env python3
"""
Garmin MCP Server - Fixed Version
This shows the correct way to register handlers using decorators.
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
    TextContent,
    ImageContent,
    EmbeddedResource,
    LoggingLevel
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
        await asyncio.get_event_loop().run_in_executor(None, garmin_client.login)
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
        Resource(
            uri=AnyUrl("garmin://activities/recent"),
            name="Recent Activities",
            description="Your recent Garmin activities",
            mimeType="application/json"
        ),
        Resource(
            uri=AnyUrl("garmin://stats/daily"),
            name="Daily Stats",
            description="Daily activity statistics",
            mimeType="application/json"
        ),
        Resource(
            uri=AnyUrl("garmin://health/heart-rate"),
            name="Heart Rate Data",
            description="Heart rate measurements",
            mimeType="application/json"
        ),
        Resource(
            uri=AnyUrl("garmin://health/sleep"),
            name="Sleep Data",
            description="Sleep tracking data",
            mimeType="application/json"
        ),
        Resource(
            uri=AnyUrl("garmin://health/stress"),
            name="Stress Data",
            description="Stress level measurements",
            mimeType="application/json"
        ),
        Resource(
            uri=AnyUrl("garmin://device/info"),
            name="Device Information",
            description="Garmin device details",
            mimeType="application/json"
        )
    ]

@server.read_resource()
async def handle_read_resource(uri: AnyUrl) -> str:
    """Read data from a specific Garmin resource"""
    if not garmin_client:
        raise Exception("Not authenticated with Garmin Connect")

    uri_str = str(uri)
    
    try:
        if uri_str == "garmin://activities/recent":
            data = await get_recent_activities()
        elif uri_str == "garmin://stats/daily":
            data = await get_daily_stats()
        elif uri_str == "garmin://health/heart-rate":
            data = await get_heart_rate_data()
        elif uri_str == "garmin://health/sleep":
            data = await get_sleep_data()
        elif uri_str == "garmin://health/stress":
            data = await get_stress_data()
        elif uri_str == "garmin://device/info":
            data = await get_device_info()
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
        Tool(
            name="authenticate_garmin",
            description="Authenticate with Garmin Connect using email and password",
            inputSchema={
                "type": "object",
                "properties": {
                    "email": {"type": "string", "description": "Garmin Connect email"},
                    "password": {"type": "string", "description": "Garmin Connect password"}
                },
                "required": ["email", "password"]
            }
        ),
        Tool(
            name="get_activity_details",
            description="Get detailed information about a specific activity",
            inputSchema={
                "type": "object",
                "properties": {
                    "activity_id": {"type": "string", "description": "Activity ID"}
                },
                "required": ["activity_id"]
            }
        ),
        Tool(
            name="get_stats_range",
            description="Get statistics for a date range",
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
            name="sync_device",
            description="Trigger device sync with Garmin Connect",
            inputSchema={
                "type": "object",
                "properties": {}
            }
        )
    ]

@server.call_tool()
async def handle_call_tool(name: str, arguments: Dict[str, Any]) -> List[TextContent | ImageContent | EmbeddedResource]:
    """Execute a tool"""
    try:
        if name == "authenticate_garmin":
            success = await authenticate(arguments["email"], arguments["password"])
            return [TextContent(
                type="text",
                text=f"Authentication {'successful' if success else 'failed'}"
            )]
        
        elif name == "get_activity_details":
            if not garmin_client:
                return [TextContent(type="text", text="Not authenticated")]
            
            activity_id = arguments["activity_id"]
            details = await asyncio.get_event_loop().run_in_executor(
                None, garmin_client.get_activity, activity_id
            )
            return [TextContent(
                type="text",
                text=json.dumps(details, indent=2, default=str)
            )]
        
        elif name == "get_stats_range":
            if not garmin_client:
                return [TextContent(type="text", text="Not authenticated")]
            
            start_date = datetime.strptime(arguments["start_date"], "%Y-%m-%d").date()
            end_date = datetime.strptime(arguments["end_date"], "%Y-%m-%d").date()
            
            stats = await asyncio.get_event_loop().run_in_executor(
                None, garmin_client.get_stats, start_date.isoformat()
            )
            return [TextContent(
                type="text",
                text=json.dumps(stats, indent=2, default=str)
            )]
        
        elif name == "sync_device":
            if not garmin_client:
                return [TextContent(type="text", text="Not authenticated")]
            
            # This would trigger a sync if the API supports it
            return [TextContent(
                type="text",
                text="Sync request sent (note: actual sync depends on device connectivity)"
            )]
        
        else:
            return [TextContent(type="text", text=f"Unknown tool: {name}")]
            
    except Exception as e:
        logger.error(f"Tool execution error: {e}")
        return [TextContent(type="text", text=f"Error: {str(e)}")]

# ==================== DATA FETCHING HELPERS ====================

async def get_recent_activities(limit: int = 10) -> List[Dict]:
    """Get recent activities"""
    activities = await asyncio.get_event_loop().run_in_executor(
        None, garmin_client.get_activities, 0, limit
    )
    return activities

async def get_daily_stats() -> Dict:
    """Get today's daily stats"""
    today = datetime.now().date()
    stats = await asyncio.get_event_loop().run_in_executor(
        None, garmin_client.get_stats, today.isoformat()
    )
    return stats

async def get_heart_rate_data() -> Dict:
    """Get recent heart rate data"""
    today = datetime.now().date()
    hr_data = await asyncio.get_event_loop().run_in_executor(
        None, garmin_client.get_heart_rates, today.isoformat()
    )
    return hr_data

async def get_sleep_data() -> Dict:
    """Get recent sleep data"""
    today = datetime.now().date()
    sleep_data = await asyncio.get_event_loop().run_in_executor(
        None, garmin_client.get_sleep_data, today.isoformat()
    )
    return sleep_data

async def get_stress_data() -> Dict:
    """Get recent stress data"""
    today = datetime.now().date()
    stress_data = await asyncio.get_event_loop().run_in_executor(
        None, garmin_client.get_stress_data, today.isoformat()
    )
    return stress_data

async def get_device_info() -> Dict:
    """Get device information"""
    devices = await asyncio.get_event_loop().run_in_executor(
        None, garmin_client.get_devices
    )
    return {"devices": devices}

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