"""Map tile proxy: downloads, simplifies (minimalist rendering), recolors in LCD green/olive (project look)
and caches on disk. The phone only talks to this server."""
import asyncio, hashlib, io, os

import httpx
from PIL import Image, ImageOps

from . import config

TILE_URL = config.env("TILE_URL") or "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
UA = "beepad/1.0 (self-hosted, personal use)"   # required by the OSM usage policy
DARK, MID, LIGHT = "#1A2410", "#8E9A78", "#E3E8D0"
STYLE = "m3"      # changing this value invalidates the cache (the folder depends on the style and TILE_URL)
_KEY = hashlib.sha1((STYLE + TILE_URL).encode()).hexdigest()[:8]
CACHE_MAX = int(config.env("TILE_CACHE_MB", "100")) * 1024 * 1024    # disk cap for the tile cache
_sem = asyncio.Semaphore(4)
_writes = 0
_client = None


def _style(raw: bytes) -> bytes:
    """Minimalist rendering: erase flat areas (ground, parks, pale buildings) and keep only
    what is clearly darker than the background (road outlines, rails, water, names)."""
    g = Image.open(io.BytesIO(raw)).convert("L")
    hist = g.histogram()
    bg = max(range(256), key=lambda i: hist[i])               # background level = the most frequent
    floor, span = 10, 62                                      # anti-flat-area threshold, contrast range
    lut = []
    for i in range(256):
        d = max(0, bg - i)
        v = 0 if d < floor else min(255, int((d - floor) * 255 / span))
        lut.append(255 - v)
    img = ImageOps.colorize(g.point(lut), black=DARK, mid=MID, white=LIGHT).quantize(8)
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()


def _trim():
    """Delete the least recently accessed tiles until back under 80% of the cap."""
    root = os.path.join(config.DATA_DIR, "tiles")
    files, total = [], 0
    for d, _, names in os.walk(root):
        for n in names:
            p = os.path.join(d, n)
            try:
                st = os.stat(p)
            except OSError:
                continue
            files.append((st.st_atime, st.st_size, p))
            total += st.st_size
    if total <= CACHE_MAX:
        return
    files.sort()
    for _, size, p in files:
        if total <= CACHE_MAX * 0.8:
            break
        try:
            os.remove(p)
            total -= size
        except OSError:
            pass


async def get_tile(z: int, x: int, y: int) -> bytes:
    if not (10 <= z <= 19) or not (0 <= x < 2 ** z) or not (0 <= y < 2 ** z):
        raise ValueError("tile out of bounds")
    path = os.path.join(config.DATA_DIR, "tiles", _KEY, str(z), str(x), f"{y}.png")
    if os.path.exists(path):
        with open(path, "rb") as f:
            return f.read()
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=15, headers={"User-Agent": UA})
    async with _sem:
        r = await _client.get(TILE_URL.format(z=z, x=x, y=y))
        r.raise_for_status()
    png = await asyncio.get_running_loop().run_in_executor(None, _style, r.content)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(png)
    os.replace(tmp, path)
    global _writes
    _writes += 1
    if _writes % 100 == 0:
        asyncio.get_running_loop().run_in_executor(None, _trim)
    return png
