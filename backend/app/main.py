"""API + server for the KaiOS web apps. NO route, volume or network to the vault."""
import asyncio, hmac, mimetypes, os
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from pydantic import BaseModel

from . import config, hermes, idfm, media, tiles, velib, voice
from .matrix_service import matrix
from .security import RateLimiter, Signer, client_ip, new_sid, verify_password

mimetypes.add_type("application/x-web-app-manifest+json", ".webapp")
signer = Signer(config.SESSION_SECRET, "kaios-session", config.SESSION_DAYS * 86400)
limiter = RateLimiter()
DIAG_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "diagnostics")


@asynccontextmanager
async def lifespan(app):
    await matrix.start()
    yield
    await matrix.stop()


class SmartGZip:
    """gzip for text responses (JS/CSS/JSON: ui.js 24 KB -> 8 KB on the phone's 4G), except excluded prefixes."""
    def __init__(self, app, skip=()):
        self.app, self.skip = app, tuple(skip)
        self.gz = GZipMiddleware(app, minimum_size=500)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and not scope["path"].startswith(self.skip):
            await self.gz(scope, receive, send)
        else:
            await self.app(scope, receive, send)


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SmartGZip, skip=("/tiles",))   # /tiles already PNG; vault: no gzip on /api


@app.middleware("http")
async def headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ───────────── Auth ─────────────
def current_sid(request: Request) -> str:
    data = signer.read(request.cookies.get(config.COOKIE_NAME, ""))
    if not data or "sid" not in data:
        raise HTTPException(401, "auth")
    return data["sid"]


class LoginBody(BaseModel):
    password: str


api = APIRouter(prefix="/api")


@api.post("/login")
async def login(body: LoginBody, request: Request, response: Response):
    ip = client_ip(request) or "?"
    if limiter.blocked(ip):
        raise HTTPException(429, "Too many attempts. Try again later.")
    if not config.MASTER_PASSWORD_HASH or not verify_password(body.password, config.MASTER_PASSWORD_HASH):
        limiter.fail(ip)
        await asyncio.sleep(1)
        raise HTTPException(401, "Incorrect password")
    limiter.reset(ip)
    response.set_cookie(config.COOKIE_NAME, signer.make({"sid": new_sid()}),
                        max_age=config.SESSION_DAYS * 86400, httponly=True,
                        secure=config.COOKIE_SECURE, samesite="lax", path="/")
    return {"ok": True, "secure_cookie": config.COOKIE_SECURE}


@api.post("/logout")
async def logout(response: Response):
    response.delete_cookie(config.COOKIE_NAME, path="/")
    return {"ok": True}


@api.get("/me")
async def me(sid: str = Depends(current_sid)):
    return {"ok": True, "matrix": matrix.status()}


secured = APIRouter(prefix="/api", dependencies=[Depends(current_sid)])


class Text(BaseModel):
    text: str


# ───────────── Matrix ─────────────
@secured.get("/matrix/rooms")
async def rooms():
    return await _wrap(matrix.rooms())


@secured.get("/matrix/rooms/{room_id}/messages")
async def room_messages(room_id: str, limit: int = 10, before: str = ""):
    return await _wrap(matrix.messages(room_id, max(1, min(limit, 50)), before[:300] or None))


@secured.get("/matrix/search")
async def matrix_search(q: str = ""):
    return await _wrap(matrix.search(q.strip()[:60]))


class DM(BaseModel):
    user_id: str


@secured.post("/matrix/dm")
async def matrix_dm(body: DM):
    return await _wrap(matrix.start_dm(body.user_id.strip()))


@secured.post("/matrix/rooms/{room_id}/send")
async def room_send(room_id: str, body: Text):
    if not body.text.strip():
        raise HTTPException(400, "empty")
    return await _wrap(matrix.send(room_id, body.text.strip()[:4000]))


class Position(BaseModel):
    lat: float
    lon: float
    accuracy: float = 0


@secured.post("/matrix/rooms/{room_id}/send_location")
async def room_send_location(room_id: str, body: Position):
    if not (-90 <= body.lat <= 90 and -180 <= body.lon <= 180):
        raise HTTPException(400, "invalid position")
    return await _wrap(matrix.send_location(room_id, body.lat, body.lon, body.accuracy))


@secured.post("/matrix/rooms/{room_id}/send_media")
async def room_send_media(room_id: str, request: Request, kind: str = "file", name: str = "", duration: int = 0):
    """Body = raw bytes; Content-Type = MIME type. kind: voice | image | file."""
    if kind not in ("voice", "image", "file"):
        raise HTTPException(400, "invalid kind")
    data = await request.body()
    if not data or len(data) > media.MAX_BYTES:
        raise HTTPException(400, "empty or too large file (25 MB max)")
    mime = (request.headers.get("content-type") or "application/octet-stream").split(";")[0].strip()
    safe = os.path.basename(name.replace("\\", "/")).strip()[:120]
    w = h = None
    try:
        if kind == "voice":
            data, mime = await media.to_ogg_opus(data), "audio/ogg"
            safe = "voice.ogg"
        elif kind == "image":
            data, w, h = media.shrink_image(data)
            mime = "image/jpeg"
            safe = (os.path.splitext(safe)[0] or "photo") + ".jpg"
        else:
            safe = safe or "file"
            mime = mimetypes.guess_type(safe)[0] or mime
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, f"conversion failed: {e}")
    return await _wrap(matrix.send_media(room_id, kind, data, mime, safe, duration, w, h))


_media_cache = {}   # (event_id, mode) -> (bytes, mime); small LRU cache


async def _media(event_id, mode):
    key = (event_id, mode)
    if key in _media_cache:
        _media_cache[key] = _media_cache.pop(key)
        return _media_cache[key]
    data, mime, kind = await _wrap(matrix.fetch_media(event_id))
    try:
        if kind == "image":
            side = 220 if mode == "thumb" else 1000
            data, _, _ = media.shrink_image(data, side)
            mime = "image/jpeg"
        elif kind == "audio":
            data, mime = await media.to_ogg_opus(data), "audio/ogg"
    except Exception as e:
        raise HTTPException(400, f"conversion failed: {e}")
    _media_cache[key] = (data, mime)
    while len(_media_cache) > 24:
        _media_cache.pop(next(iter(_media_cache)))
    return data, mime


@secured.get("/matrix/media/{event_id}")
async def matrix_media(event_id: str, mode: str = "thumb"):
    """Decrypted image (mode=thumb|full) or audio of an already listed message."""
    data, mime = await _media(event_id, mode if mode in ("thumb", "full") else "full")
    return Response(data, media_type=mime, headers={"Cache-Control": "private, max-age=600"})


@secured.post("/matrix/media/{event_id}/transcribe")
async def matrix_media_transcribe(event_id: str):
    data, _ = await _media(event_id, "full")
    return {"text": await _wrap(voice.transcribe(data))}


# ───────────── Voice ─────────────
@secured.post("/stt")
async def stt(request: Request):
    audio = await request.body()
    if not audio or len(audio) > 5_000_000:
        raise HTTPException(400, "invalid audio")
    return {"text": await _wrap(voice.transcribe(audio))}


@secured.post("/tts")
async def tts(body: Text):
    wav = await _wrap(voice.synthesize(body.text))
    return Response(wav, media_type="audio/wav")


# ───────────── Hermes ─────────────
@api.post("/hermes/chat")
async def hermes_chat(body: Text, sid: str = Depends(current_sid)):
    return {"answer": await _wrap(hermes.chat(sid, body.text.strip()[:2000]))}


@api.post("/hermes/reset")
async def hermes_reset(sid: str = Depends(current_sid)):
    hermes.reset(sid)
    return {"ok": True}


# ───────────── VeliBest ─────────────
@secured.get("/velib/nearby")
async def velib_nearby(lat: float = None, lon: float = None, limit: int = 8, active: bool = False):
    return await _wrap(velib.nearby(lat, lon, min(limit, 30), active))


@secured.get("/velib/search")
async def velib_search(q: str, lat: float = None, lon: float = None):
    return await _wrap(velib.search(q.strip()[:60], lat, lon))


@secured.get("/velib/station/{station_id}/bikes")
async def velib_bikes(station_id: str):
    return await _wrap(velib.station_bikes(station_id))


@secured.get("/velib/bike/{bike_id}")
async def velib_bike(bike_id: str):
    return await _wrap(velib.bike_detail(bike_id))


@secured.get("/velib/station/{station_id}")
async def velib_station(station_id: str, lat: float = None, lon: float = None):
    return await _wrap(velib.station(station_id, lat, lon))


# ───────────── IDFM ─────────────
@secured.get("/idfm/types")
async def idfm_types():
    return [{"key": k, "label": v["label"]} for k, v in idfm.TYPES.items()]


@secured.get("/idfm/places")
async def idfm_places():
    return idfm.places()


@secured.get("/idfm/search")
async def idfm_search(q: str, type: str = None):
    return await _wrap(idfm.search_stops(q, type))


@secured.get("/idfm/lines")
async def idfm_lines(type: str):
    if type not in idfm.TYPES:
        raise HTTPException(400, "type")
    return await _wrap(idfm.lines(type))


@secured.get("/idfm/stops")
async def idfm_stops(type: str, line: str, q: str = None):
    if type not in idfm.TYPES:
        raise HTTPException(400, "type")
    return await _wrap(idfm.stops_of_line(type, line, q))


@secured.get("/idfm/nearby")
async def idfm_nearby(lat: float = None, lon: float = None, type: str = None, radius: int = 600):
    return await _wrap(idfm.stops_near(lat, lon, type, min(radius, 2000)))


@secured.get("/idfm/departures")
async def idfm_departures(stop_id: str, minutes: int = 120, line: str = ""):
    return await _wrap(idfm.departures(stop_id, min(minutes, 240), line=line[:12] or None))


@secured.get("/idfm/journeys")
async def idfm_journeys(origin: str = Query(..., alias="from"), to: str = "", count: int = 3):
    try:
        idfm._place(origin), idfm._place(to)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return await _wrap(idfm.journeys(origin, to, count))


@app.get("/tiles/{z}/{x}/{y}.png", dependencies=[Depends(current_sid)])
async def tile(z: int, x: int, y: int):
    try:
        png = await tiles.get_tile(z, x, y)
    except ValueError:
        raise HTTPException(404, "tile")
    except Exception as e:
        raise HTTPException(502, f"tile: {type(e).__name__}")
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=604800"})


async def _wrap(coro):
    try:
        return await coro
    except HTTPException:
        raise
    except KeyError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(502, f"{type(e).__name__}: {str(e)[:200]}")


# ───────────── Internal (MCP only: loopback + token) ─────────────
def internal_only(request: Request):
    host = request.client.host if request.client else ""
    tok = request.headers.get("x-internal-token", "")
    if request.headers.get("x-forwarded-for") or request.headers.get("forwarded"):
        raise HTTPException(403, "internal")          # request coming from a tunnel/proxy: never allowed
    if host not in ("127.0.0.1", "::1") or not config.INTERNAL_TOKEN \
            or not hmac.compare_digest(tok, config.INTERNAL_TOKEN):
        raise HTTPException(403, "internal")


internal = APIRouter(prefix="/internal", dependencies=[Depends(internal_only)])


@internal.get("/rooms")
async def i_rooms(limit: int = 30):
    return await _wrap(matrix.rooms(limit))


@internal.get("/rooms/{room_id}/messages")
async def i_msgs(room_id: str, limit: int = 20):
    return await _wrap(matrix.messages(room_id, min(limit, 50), None, mark_read=False))   # the agent reads without marking "read" on your behalf


@internal.post("/rooms/{room_id}/send")
async def i_send(room_id: str, body: Text):
    return await _wrap(matrix.send(room_id, body.text.strip()[:4000]))


class TrustBody(BaseModel):
    key: str


@internal.post("/matrix/trust")
async def matrix_trust(b: TrustBody):
    try:
        return await matrix.trust(b.key)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, f"{type(e).__name__}: {str(e)[:200]}")


@internal.get("/matrix/shapes")
async def matrix_shapes():
    return await _wrap(matrix.shapes())


@internal.get("/diagnostics")
async def i_diag_list():
    return sorted(f[:-3] for f in os.listdir(DIAG_DIR) if f.endswith(".sh"))


@internal.post("/diagnostics/{name}")
async def i_diag_run(name: str):
    if name not in await i_diag_list():          # strict allowlist, no free path
        raise HTTPException(404, "unknown script")
    p = await asyncio.create_subprocess_exec(
        "/bin/sh", os.path.join(DIAG_DIR, name + ".sh"),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(p.communicate(), 20)
    except asyncio.TimeoutError:
        p.kill()
        raise HTTPException(504, "timeout")
    return {"exit": p.returncode, "output": out.decode(errors="replace")[:6000]}


app.include_router(api)
app.include_router(secured)
app.include_router(internal)
app.mount("/", StaticFiles(directory=config.WEB_DIR, html=True), name="web")
