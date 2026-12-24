"""Prepare media sent from the phone (voice, photo) before sending to Matrix."""
import asyncio, io

MAX_BYTES = 25_000_000


async def to_ogg_opus(data: bytes) -> bytes:
    """Phone voice note (ogg/opus or other) -> mono 48 kHz ogg/opus, the format expected by bridges (WhatsApp...)."""
    p = await asyncio.create_subprocess_exec(
        "ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-vn", "-ac", "1", "-ar", "48000",
        "-c:a", "libopus", "-b:a", "32k", "-f", "ogg", "pipe:1",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await asyncio.wait_for(p.communicate(data), 60)
    if p.returncode != 0 or not out:
        raise RuntimeError("ffmpeg: " + err.decode()[:200])
    return out


def shrink_image(data: bytes, max_side: int = 1600):
    """Photo -> resized JPEG (EXIF orientation applied). Returns (bytes, width, height)."""
    from PIL import Image, ImageOps
    im = Image.open(io.BytesIO(data))
    im = ImageOps.exif_transpose(im)
    if im.mode not in ("RGB", "L"):
        im = im.convert("RGB")
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=82, optimize=True)
    return buf.getvalue(), im.width, im.height
