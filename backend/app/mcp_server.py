"""MCP server (streamable HTTP, port 8765) for Hermes.
It only reaches the backend over loopback (/internal/*) and public transport APIs.
No tool, route or network leads to the vault."""
import hmac

import httpx
import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from . import config, idfm, velib

mcp = FastMCP("kaios", host="0.0.0.0", port=8765,
              transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
API = "http://127.0.0.1:8080/internal"
H = {"X-Internal-Token": config.INTERNAL_TOKEN}


async def _call(method, path, **kw):
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.request(method, API + path, headers=H, **kw)
        r.raise_for_status()
        return r.json()


@mcp.tool()
async def beeper_list_rooms(limit: int = 20) -> list:
    """List messaging rooms (WhatsApp, Signal, Telegram...) sorted by recent activity."""
    return await _call("GET", "/rooms", params={"limit": limit})


@mcp.tool()
async def beeper_read_messages(room_id: str, limit: int = 15) -> dict:
    """Read the latest messages of a room (room_id from beeper_list_rooms)."""
    return await _call("GET", f"/rooms/{room_id}/messages", params={"limit": limit})


@mcp.tool()
async def beeper_send_message(room_id: str, text: str) -> dict:
    """Send a text message to a room. Only use on explicit user request."""
    return await _call("POST", f"/rooms/{room_id}/send", json={"text": text})


@mcp.tool()
async def velib_nearby(lat: float = 0.0, lon: float = 0.0, limit: int = 5) -> dict:
    """Nearest VeliBest stations (lat/lon = 0 -> home position)."""
    return await velib.nearby(lat or None, lon or None, limit)


@mcp.tool()
async def velib_search(query: str) -> dict:
    """Search a VeliBest station by name (e.g. 'Saint-Lazare')."""
    return await velib.search(query)


@mcp.tool()
async def velib_station_bikes(station_id: str) -> dict:
    """All available bikes at a VeliBest station, best (score, battery) to worst."""
    return await velib.station_bikes(station_id)


@mcp.tool()
async def velib_bike_detail(bike_id: str) -> dict:
    """Bike stats: score, battery, trip count, latest trips (duration, distance, speed)."""
    return await velib.bike_detail(bike_id)


@mcp.tool()
async def idfm_search_station(query: str, transport_type: str = "") -> list:
    """Search an IDFM station by name. transport_type: metro|rer|transilien|tram or empty."""
    return await idfm.search_stops(query, transport_type or None)


@mcp.tool()
async def idfm_itinerary(from_stop_id: str, to_stop_id: str, count: int = 3) -> dict:
    """Public transport itineraries (real time) between two stations (ids from idfm_search_station),
    or "lat,lon". Gives times, duration, transfers, lines and walking."""
    return await idfm.journeys(from_stop_id, to_stop_id, count)


@mcp.tool()
async def idfm_next_departures(stop_id: str, minutes: int = 120, line: str = "") -> dict:
    """Next real-time departures of a station (stop_id from idfm_search_station) over N minutes.
    line (optional, e.g. "J"): keep only that line. Gives platform, cancelled train, delay when available."""
    return await idfm.departures(stop_id, minutes, line=line or None)


@mcp.tool()
async def list_diagnostics() -> list:
    """List the diagnostic scripts allowed in the container."""
    return await _call("GET", "/diagnostics")


@mcp.tool()
async def run_diagnostic(name: str) -> dict:
    """Run an allowlisted diagnostic script (disk, network, services, system)."""
    return await _call("POST", f"/diagnostics/{name}")


class Bearer(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        tok = request.headers.get("authorization", "").removeprefix("Bearer ")
        if not config.MCP_TOKEN or not hmac.compare_digest(tok, config.MCP_TOKEN):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return await call_next(request)


if __name__ == "__main__":
    app = mcp.streamable_http_app()
    app.add_middleware(Bearer)
    uvicorn.run(app, host="0.0.0.0", port=8765, log_level="info")
