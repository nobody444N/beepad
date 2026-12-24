import asyncio, math, time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import httpx
from . import config

_cache = {"t": 0, "data": []}


def haversine(lat1, lon1, lat2, lon2):
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def bearing(lat1, lon1, lat2, lon2):
    """Cardinal direction (8 points) from 1 to 2."""
    y = math.sin(math.radians(lon2 - lon1)) * math.cos(math.radians(lat2))
    x = (math.cos(math.radians(lat1)) * math.sin(math.radians(lat2))
         - math.sin(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.cos(math.radians(lon2 - lon1)))
    b = (math.degrees(math.atan2(y, x)) + 360) % 360
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][int((b + 22.5) // 45) % 8]


def quality(s):
    """Score /10 computed locally (the API provides no score):
    availability (bikes / capacity) + mechanical/electric mix + free docks + status."""
    if s.get("status") != "active":
        return 0
    cap = max(s.get("capacity") or 1, 1)
    mech, eb = s.get("mechanical_bikes") or 0, s.get("ebikes") or 0
    docks = s.get("docks_available") or 0
    score = 5 * min((mech + eb) / (cap * 0.4), 1)
    score += 2 if (mech and eb) else 1 if (mech + eb) else 0
    score += 2 if docks > 0 else 0
    score += 1 if docks >= 3 else 0
    return round(min(score, 10))


async def all_stations():
    if time.time() - _cache["t"] < 45:
        return _cache["data"]
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.get(f"{config.VELIBEST_API}/stations")
            r.raise_for_status()
            _cache.update(t=time.time(), data=r.json().get("data") or [])
    except Exception:
        if not _cache["data"]:
            raise                       # no cache: raise the error
        # otherwise: serve the last known data rather than crash
    return _cache["data"]


def shape(s, lat, lon):
    d = haversine(lat, lon, s["latitude"], s["longitude"])
    return {"id": s["id"], "name": s["name"], "lat": s["latitude"], "lon": s["longitude"],
            "dist_m": round(d), "dir": bearing(lat, lon, s["latitude"], s["longitude"]),
            "mech": s.get("mechanical_bikes") or 0, "ebikes": s.get("ebikes") or 0,
            "docks": s.get("docks_available") or 0, "capacity": s.get("capacity") or 0,
            "status": s.get("status"), "score": quality(s), "updated": s.get("last_updated")}


async def nearby(lat=None, lon=None, limit=8, only_active=False):
    lat = config.HOME_LAT if lat is None else lat
    lon = config.HOME_LON if lon is None else lon
    out = [shape(s, lat, lon) for s in await all_stations()
           if s.get("latitude") is not None and (not only_active or s.get("status") == "active")]
    out.sort(key=lambda x: x["dist_m"])
    return {"origin": {"lat": lat, "lon": lon}, "stations": out[:limit]}


async def station(station_id, lat=None, lon=None):
    lat = config.HOME_LAT if lat is None else lat
    lon = config.HOME_LON if lon is None else lon
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get(f"{config.VELIBEST_API}/stations/{station_id}")
        r.raise_for_status()
        return shape(r.json()["data"], lat, lon)


async def search(query, lat=None, lon=None, limit=10):
    """Search by name via /stations/search?query=."""
    lat = config.HOME_LAT if lat is None else lat
    lon = config.HOME_LON if lon is None else lon
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get(f"{config.VELIBEST_API}/stations/search", params={"query": query})
        r.raise_for_status()
        rows = [shape(x, lat, lon) for x in (r.json().get("data") or []) if x.get("latitude") is not None]
    rows.sort(key=lambda x: x["dist_m"])
    return {"origin": {"lat": lat, "lon": lon}, "stations": rows[:limit]}


# ───────── individual bikes (score, battery, rides) ─────────
def _dt(iso):
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone.utc)
    except Exception:
        return None


def _ago_min(iso):
    d = _dt(iso)
    return None if not d else max(0, int((datetime.now(timezone.utc) - d).total_seconds() // 60))


def _local(iso, fmt="%d/%m %H:%M"):
    d = _dt(iso)
    return d.astimezone(ZoneInfo("Europe/Paris")).strftime(fmt) if d else None


def shape_bike(b):
    return {"id": b["id"], "type": "elec" if b.get("type") in ("electric", "ebike") else "meca",
            "battery": b.get("battery_level"), "score": b.get("score") or 0, "rate": b.get("bikeRate"),
            "dock": b.get("dockPosition"), "status": b.get("status"), "rides": b.get("ridesCount"),
            "last_ride": b.get("lastRideTime"), "last_ride_ago_min": _ago_min(b.get("lastRideTime")),
            "last_ride_local": _local(b.get("lastRideTime")), "station_id": b.get("station_id")}


async def station_bikes(station_id):
    """All bikes the API knows for the station: available first (best score first),
    then unavailable ones (maintenance...). `total` = bikes reported by the station (counter),
    `tracked` = bikes actually tracked by the API (often fewer)."""
    base = config.VELIBEST_API
    async with httpx.AsyncClient(timeout=15) as c:
        rd, ra = await asyncio.gather(c.get(f"{base}/stations/{station_id}/details"),
                                      c.get(f"{base}/bikes/station/{station_id}"))
        rd.raise_for_status()
        d = rd.json()["data"]
        allb = (ra.json().get("data") or []) if ra.status_code == 200 else []
    rich = {b["id"]: b for b in d.get("bikes", [])}         # ridesCount / lastRideTime are only in /details
    seen, merged = set(), []
    for b in allb + list(rich.values()):
        if b["id"] in seen:
            continue
        seen.add(b["id"])
        merged.append({**b, **rich.get(b["id"], {})})
    bikes = [shape_bike(b) for b in merged]
    bikes.sort(key=lambda b: (b["status"] == "available", b["score"], b["battery"] or 0), reverse=True)
    n = 0
    for b in bikes:
        b["rank"] = None if b["status"] != "available" else (n := n + 1)
    return {"station": {"id": d["id"], "name": d["name"], "status": d.get("status")},
            "total": (d.get("mechanical_bikes") or 0) + (d.get("ebikes") or 0),
            "tracked": len(bikes), "available": n, "count": len(bikes), "bikes": bikes}


async def _names():
    try:
        return {s["id"]: s["name"] for s in await all_stations()}
    except Exception:
        return {}


async def bike_detail(bike_id, rides=5):
    base = config.VELIBEST_API
    async with httpx.AsyncClient(timeout=15) as c:
        rb, rr = await asyncio.gather(c.get(f"{base}/bikes/{bike_id}"),
                                      c.get(f"{base}/rides/bike/{bike_id}", params={"limit": rides}))
        rb.raise_for_status()
        bike = shape_bike(rb.json()["data"])
        rides_raw = rr.json().get("data") or [] if rr.status_code == 200 else []
    names = await _names()
    out = []
    for r in rides_raw:
        out.append({"start": names.get(r.get("start_station_id"), r.get("start_station_id")),
                    "end": names.get(r.get("end_station_id"), r.get("end_station_id")),
                    "when": _local(r.get("start_time")), "min": round(r.get("duration_minutes") or 0),
                    "km": round((r.get("distance_meters") or 0) / 1000, 1),
                    "kmh": round(r.get("average_speed_kmh") or 0, 1), "status": r.get("status")})
    bike["station_name"] = names.get(bike["station_id"], bike["station_id"])
    return {"bike": bike, "rides": out}
