"""IDFM: stop search (open data) + real-time next departures (PRIM / Navitia)."""
import asyncio, re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from . import config
from .velib import haversine

PARIS = ZoneInfo("Europe/Paris")
ODS = "https://data.iledefrance-mobilites.fr/api/explore/v2.1/catalog/datasets/arrets-lignes/records"
NAVITIA = "https://prim.iledefrance-mobilites.fr/marketplace/v2/navitia"

# Transport types -> value of the open data `mode` field
TYPES = {
    "metro": {"label": "Metro", "mode": "Metro"},
    "rer": {"label": "RER", "mode": "RapidTransit"},
    "transilien": {"label": "Train", "mode": "LocalTrain"},
    "tram": {"label": "Tram", "mode": "Tramway"},
}

# "By location" dropdown (lat, lon)
PLACES = [
    ("Home (config)", None, None),
    ("Paris - Chatelet", 48.8586, 2.3472),
    ("Paris - Gare du Nord", 48.8809, 2.3553),
    ("Paris - Gare de Lyon", 48.8443, 2.3744),
    ("Paris - Saint-Lazare", 48.8763, 2.3253),
    ("Paris - Montparnasse", 48.8420, 2.3219),
    ("Paris - Gare de l'Est", 48.8768, 2.3592),
    ("Paris - Bastille", 48.8532, 2.3692),
    ("Paris - Republique", 48.8674, 2.3636),
    ("Paris - Nation", 48.8483, 2.3959),
    ("Paris - La Defense", 48.8924, 2.2362),
    ("Paris - Opera", 48.8707, 2.3318),
    ("Paris - Denfert-Rochereau", 48.8339, 2.3324),
    ("Paris - Place d'Italie", 48.8312, 2.3555),
    ("Paris - Belleville", 48.8721, 2.3768),
    ("Boulogne-Billancourt", 48.8397, 2.2399),
    ("Saint-Denis", 48.9362, 2.3574),
    ("Versailles", 48.8014, 2.1301),
    ("Massy-Palaiseau", 48.7262, 2.2582),
    ("Orly Aeroport", 48.7262, 2.3652),
    ("CDG Aeroport", 49.0097, 2.5479),
]


def _q(s: str) -> str:
    return s.replace('"', " ").replace("\\", " ").strip()


def _type_where(t):
    mode = TYPES[t]["mode"]
    return f'mode="{mode}"'


async def _ods(select, where, group_by=None, order_by=None, limit=40):
    params = {"select": select, "where": where, "limit": limit}
    if group_by:
        params["group_by"] = group_by
    if order_by:
        params["order_by"] = order_by
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.get(ODS, params=params)
        r.raise_for_status()
        return r.json().get("results", [])


def _stops(rows):
    out, seen = [], set()
    for r in rows:
        if r["stop_id"] in seen:                 # a stop can appear several times (slightly different coords)
            continue
        seen.add(r["stop_id"])
        out.append({"id": r["stop_id"], "name": r["stop_name"], "town": r.get("nom_commune") or "",
                    "lat": r.get("la"), "lon": r.get("lo")})
    return out


async def search_stops(q, type_=None, limit=20):
    where = f'search(stop_name,"{_q(q)}")'
    if type_ in TYPES:
        where += " and " + _type_where(type_)
    else:
        where += ' and mode in ("Metro","RapidTransit","LocalTrain","Tramway")'
    rows = await _ods("stop_id,stop_name,nom_commune,stop_lat as la,stop_lon as lo,count(*) as n", where,
                      "stop_id,stop_name,nom_commune,stop_lat,stop_lon", "n desc", limit * 2)
    return _stops(rows)[:limit]


async def lines(type_):
    rows = await _ods("shortname,route_long_name,count(*) as n", _type_where(type_),
                      "shortname,route_long_name", "shortname", 100)
    seen, out = set(), []
    for r in rows:
        k = r["shortname"]
        if k and k not in seen:
            seen.add(k)
            out.append({"line": k, "name": r.get("route_long_name") or ""})
    out.sort(key=lambda x: (len(x["line"]), x["line"]))
    return out


async def stops_of_line(type_, line, q=None, limit=60):
    where = f'{_type_where(type_)} and shortname="{_q(line)}"'
    if q:
        where += f' and search(stop_name,"{_q(q)}")'
    rows = await _ods("stop_id,stop_name,nom_commune,stop_lat as la,stop_lon as lo,count(*) as n", where,
                      "stop_id,stop_name,nom_commune,stop_lat,stop_lon", "stop_name", limit * 2)
    return _stops(rows)


async def stops_near(lat=None, lon=None, type_=None, radius=500, limit=25):
    lat = config.HOME_LAT if lat is None else lat
    lon = config.HOME_LON if lon is None else lon
    where = f"within_distance(pointgeo, geom'POINT({lon} {lat})', {int(radius)}m)"
    if type_ in TYPES:
        where += " and " + _type_where(type_)
    else:
        where += ' and mode in ("Metro","RapidTransit","LocalTrain","Tramway")'
    rows = await _ods("stop_id,stop_name,nom_commune,stop_lat as la,stop_lon as lo",
                      where, "stop_id,stop_name,nom_commune,stop_lat,stop_lon", None, 100)
    out, seen = [], set()
    for r in rows:
        if r["stop_id"] in seen:
            continue
        seen.add(r["stop_id"])
        d = haversine(lat, lon, float(r["la"]), float(r["lo"])) if r.get("la") else 0
        out.append({"id": r["stop_id"], "name": r["stop_name"], "town": r.get("nom_commune") or "",
                    "dist_m": round(d), "lat": r.get("la"), "lon": r.get("lo")})
    out.sort(key=lambda x: x["dist_m"])
    return {"origin": {"lat": lat, "lon": lon}, "stops": out[:limit]}


def places():
    return [{"idx": i, "name": n, "lat": la if la is not None else config.HOME_LAT,
             "lon": lo if lo is not None else config.HOME_LON}
            for i, (n, la, lo) in enumerate(PLACES)]


def _parse(dt):
    return datetime.strptime(dt, "%Y%m%dT%H%M%S").replace(tzinfo=PARIS)


SIRI = "https://prim.iledefrance-mobilites.fr/marketplace/stop-monitoring"


def _siri_ref(stop_id):
    """Search identifier -> SIRI MonitoringRef (stop area or platform)."""
    m = re.match(r"^(?:IDFM:)?monomodalStopPlace:(\d+)$", stop_id)
    if m:
        return f"STIF:StopArea:SP:{m.group(1)}:"
    m = re.match(r"^(?:IDFM:)?(\d+)$", stop_id)
    return f"STIF:StopPoint:Q:{m.group(1)}:" if m else None


def _val(x):
    if isinstance(x, list):
        x = x[0] if x else None
    return (x.get("value") if isinstance(x, dict) else x) or None


async def _siri_info(c, stop_id):
    """Announced platform / cancelled train / train at stop, by train number. Failure = no enrichment (never an error)."""
    ref = _siri_ref(stop_id)
    if not ref:
        return {}
    try:
        r = await c.get(SIRI, params={"MonitoringRef": ref}, headers={"apikey": config.IDFM_PRIM_KEY}, timeout=10)
        r.raise_for_status()
        visits = r.json()["Siri"]["ServiceDelivery"]["StopMonitoringDelivery"][0].get("MonitoredStopVisit", [])
    except Exception:
        return {}
    out = {}
    for v in visits:
        j = v.get("MonitoredVehicleJourney", {})
        call = j.get("MonitoredCall", {})
        num = _val(j.get("VehicleJourneyName")) or _val((j.get("TrainNumbers") or {}).get("TrainNumberRef"))
        if not num:
            continue
        plat = _val(call.get("DeparturePlatformName"))
        out[str(num)] = {"platform": None if (not plat or plat.lower() == "unknown") else plat,
                         "cancelled": call.get("DepartureStatus") == "cancelled",
                         "at_stop": bool(call.get("VehicleAtStop"))}
    return out


async def departures(stop_id, minutes=120, count=40, line=None):
    """Next departures over `minutes` (default 2 h), real-time when available.
    line: keep ONLY this line (e.g. "J", "14"). Platform / cancellation added via SIRI when the API provides them."""
    if not config.IDFM_PRIM_KEY:
        raise RuntimeError("IDFM_PRIM_KEY missing")
    # search identifiers (IDFM:xxxx / IDFM:monomodalStopPlace:xxxx) are navitia "stop_point" stops
    obj = ("stop_areas/" + stop_id) if stop_id.startswith("stop_area:") else \
          "stop_points/" + (stop_id if stop_id.startswith("stop_point:") else "stop_point:" + stop_id)
    now = datetime.now(PARIS)
    line = (line or "").strip() or None
    params = {"from_datetime": now.strftime("%Y%m%dT%H%M%S"), "duration": minutes * 60,
              "count": 300 if line else count, "data_freshness": "realtime"}
    async with httpx.AsyncClient(timeout=25) as c:
        async def nav():
            r = await c.get(f"{NAVITIA}/{obj}/departures", params=params, headers={"apikey": config.IDFM_PRIM_KEY})
            r.raise_for_status()
            return r.json()
        data, info = await asyncio.gather(nav(), _siri_info(c, stop_id))
    out = []
    for d in data.get("departures", []):
        di, sdt = d.get("display_informations", {}), d.get("stop_date_time", {})
        code = di.get("code") or di.get("label")
        if line and (code or "").upper() != line.upper():
            continue
        t = _parse(sdt["departure_date_time"])
        base = _parse(sdt.get("base_departure_date_time", sdt["departure_date_time"]))
        train = str(di.get("trip_short_name") or "") or None
        extra = info.get(train or "", {})
        out.append({"line": code, "mode": di.get("commercial_mode"), "dir": di.get("direction"),
                    "color": di.get("color"), "train": train, "mission": di.get("headsign"),
                    "time": t.strftime("%H:%M"), "in_min": max(0, int((t - now).total_seconds() // 60)),
                    "delay_min": int((t - base).total_seconds() // 60),
                    "realtime": sdt.get("data_freshness") == "realtime",
                    "platform": extra.get("platform"), "cancelled": extra.get("cancelled", False),
                    "at_stop": extra.get("at_stop", False)})
    out.sort(key=lambda x: (x["time"] < now.strftime("%H:%M"), x["time"]))   # time order, midnight included
    return {"stop_id": stop_id, "line": line, "now": now.strftime("%H:%M"), "window_min": minutes,
            "has_platforms": any(x["platform"] for x in out), "departures": out}


def _place(x):
    """Station identifier from search, or "lat,lon" (GPS) -> navitia parameter."""
    m = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$", x or "")
    if m:
        return f"{m.group(2)};{m.group(1)}"          # navitia : lon;lat
    if not re.match(r"^[A-Za-z0-9_:.\-]{3,80}$", x or ""):
        raise ValueError("invalid station")
    return x if x.startswith(("stop_point:", "stop_area:")) else "stop_point:" + x


def _hm(dt):
    return _parse(dt).strftime("%H:%M")


async def journeys(from_, to, count=3):
    """Public transport journeys (PRIM / Navitia), real-time included. from_/to: station id or "lat,lon"."""
    if not config.IDFM_PRIM_KEY:
        raise RuntimeError("IDFM_PRIM_KEY missing")
    now = datetime.now(PARIS)
    params = {"from": _place(from_), "to": _place(to), "datetime": now.strftime("%Y%m%dT%H%M%S"),
              "count": max(1, min(count, 5)), "data_freshness": "realtime"}
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{NAVITIA}/journeys", params=params, headers={"apikey": config.IDFM_PRIM_KEY})
        if r.status_code == 404:
            return {"journeys": [], "note": "no route found"}
        r.raise_for_status()
        data = r.json()
    out = []
    for j in data.get("journeys", []):
        secs = []
        for s in j.get("sections", []):
            t, dur = s.get("type"), s.get("duration", 0)
            if t == "public_transport":
                di = s.get("display_informations", {})
                secs.append({"type": "pt", "line": di.get("code") or di.get("label"), "mode": di.get("commercial_mode"),
                             "color": di.get("color"), "dir": di.get("direction"),
                             "from": (s.get("from") or {}).get("name"), "to": (s.get("to") or {}).get("name"),
                             "dep": _hm(s["departure_date_time"]), "arr": _hm(s["arrival_date_time"]),
                             "stops": max(0, len(s.get("stop_date_times", [])) - 1)})
            elif t in ("street_network", "transfer") and dur >= 60:
                secs.append({"type": "walk", "min": round(dur / 60), "to": (s.get("to") or {}).get("name")})
        out.append({"dep": _hm(j["departure_date_time"]), "arr": _hm(j["arrival_date_time"]),
                    "duration_min": round(j["duration"] / 60), "transfers": j.get("nb_transfers", 0),
                    "walk_min": round((j.get("durations") or {}).get("walking", 0) / 60), "sections": secs})
    return {"from": from_, "to": to, "now": now.strftime("%H:%M"), "journeys": out}
