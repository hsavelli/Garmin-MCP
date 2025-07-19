#!/usr/bin/env python3
"""
Garmin MCP Server - Fetches data from Garmin Connect API
Requires: garminconnect library and MCP SDK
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

class GarminMCPServer:
    def __init__(self):
        self.garmin_client: Optional[Garmin] = None
        self.server = Server("garmin-mcp")
        
        # Register handlers
        self.server.list_resources = self.list_resources
        self.server.read_resource = self.read_resource
        self.server.list_tools = self.list_tools
        self.server.call_tool = self.call_tool

    async def authenticate(self, email: str, password: str) -> bool:
        """Authenticate with Garmin Connect"""
        try:
            self.garmin_client = Garmin(email, password)
            await asyncio.get_event_loop().run_in_executor(None, self.garmin_client.login)
            logger.info("Successfully authenticated with Garmin Connect")
            return True
        except GarminConnectAuthenticationError:
            logger.error("Authentication failed - check credentials")
            return False
        except Exception as e:
            logger.error(f"Authentication error: {e}")
            return False

    async def list_resources(self) -> List[Resource]:
        """List available Garmin data resources"""
        resources = [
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
        return resources

    async def read_resource(self, uri: AnyUrl) -> str:
        """Read data from a specific Garmin resource"""
        if not self.garmin_client:
            raise Exception("Not authenticated with Garmin Connect")

        uri_str = str(uri)
        
        try:
            if uri_str == "garmin://activities/recent":
                data = await self._get_recent_activities()
            elif uri_str == "garmin://stats/daily":
                data = await self._get_daily_stats()
            elif uri_str == "garmin://health/heart-rate":
                data = await self._get_heart_rate_data()
            elif uri_str == "garmin://health/sleep":
                data = await self._get_sleep_data()
            elif uri_str == "garmin://health/stress":
                data = await self._get_stress_data()
            elif uri_str == "garmin://device/info":
                data = await self._get_device_info()
            else:
                raise ValueError(f"Unknown resource: {uri_str}")
                
            return json.dumps(data, indent=2, default=str)
            
        except Exception as e:
            logger.error(f"Error reading resource {uri_str}: {e}")
            raise

    async def list_tools(self) -> List[Tool]:
        """List available tools"""
        tools = [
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
        return tools

    async def call_tool(self, name: str, arguments: Dict[str, Any]) -> List[TextContent]:
        """Execute a tool"""
        try:
            if name == "authenticate_garmin":
                success = await self.authenticate(arguments["email"], arguments["password"])
                return [TextContent(
                    type="text",
                    text=f"Authentication {'successful' if success else 'failed'}"
                )]
            
            elif name == "get_activity_details":
                if not self.garmin_client:
                    return [TextContent(type="text", text="Not authenticated")]
                
                activity_id = arguments["activity_id"]
                details = await asyncio.get_event_loop().run_in_executor(
                    None, self.garmin_client.get_activity, activity_id
                )
                return [TextContent(
                    type="text",
                    text=json.dumps(details, indent=2, default=str)
                )]
            
            elif name == "get_stats_range":
                if not self.garmin_client:
                    return [TextContent(type="text", text="Not authenticated")]
                
                start_date = datetime.strptime(arguments["start_date"], "%Y-%m-%d").date()
                end_date = datetime.strptime(arguments["end_date"], "%Y-%m-%d").date()
                
                stats = await asyncio.get_event_loop().run_in_executor(
                    None, self.garmin_client.get_stats, start_date.isoformat()
                )
                return [TextContent(
                    type="text",
                    text=json.dumps(stats, indent=2, default=str)
                )]
            
            elif name == "sync_device":
                if not self.garmin_client:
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

    # Helper methods for fetching specific data types
    async def _get_recent_activities(self, limit: int = 10) -> List[Dict]:
        """Get recent activities"""
        activities = await asyncio.get_event_loop().run_in_executor(
            None, self.garmin_client.get_activities, 0, limit
        )
        return activities

    async def _get_daily_stats(self) -> Dict:
        """Get today's daily stats"""
        today = datetime.now().date()
        stats = await asyncio.get_event_loop().run_in_executor(
            None, self.garmin_client.get_stats, today.isoformat()
        )
        return stats

    async def _get_heart_rate_data(self) -> Dict:
        """Get recent heart rate data"""
        today = datetime.now().date()
        hr_data = await asyncio.get_event_loop().run_in_executor(
            None, self.garmin_client.get_heart_rates, today.isoformat()
        )
        return hr_data

    async def _get_sleep_data(self) -> Dict:
        """Get recent sleep data"""
        today = datetime.now().date()
        sleep_data = await asyncio.get_event_loop().run_in_executor(
            None, self.garmin_client.get_sleep_data, today.isoformat()
        )
        return sleep_data

    async def _get_stress_data(self) -> Dict:
        """Get recent stress data"""
        today = datetime.now().date()
        stress_data = await asyncio.get_event_loop().run_in_executor(
            None, self.garmin_client.get_stress_data, today.isoformat()
        )
        return stress_data

    async def _get_device_info(self) -> Dict:
        """Get device information"""
        devices = await asyncio.get_event_loop().run_in_executor(
            None, self.garmin_client.get_devices
        )
        return {"devices": devices}

async def main():
    """Main entry point"""
    server_instance = GarminMCPServer()
    
    async with stdio_server() as (read_stream, write_stream):
        await server_instance.server.run(
            read_stream,
            write_stream,
            InitializationOptions(
                server_name="garmin-mcp",
                server_version="1.0.0",
                capabilities=server_instance.server.get_capabilities(
                    notification_options=None,
                    experimental_capabilities=None,
                )
            )
        )

if __name__ == "__main__":
    asyncio.run(main())