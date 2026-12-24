import asyncio
import httpx
from . import config


async def _to_wav16k(data: bytes) -> bytes:
    p = await asyncio.create_subprocess_exec(
        "ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-ac", "1", "-ar", "16000",
        "-f", "wav", "pipe:1",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE)
    out, err = await asyncio.wait_for(p.communicate(data), 30)
    if p.returncode != 0:
        raise RuntimeError("ffmpeg: " + err.decode()[:200])
    return out


async def transcribe(audio: bytes) -> str:
    wav = await _to_wav16k(audio)
    async with httpx.AsyncClient(timeout=120) as c:
        r = await c.post(f"{config.WHISPER_URL}/inference",
                         files={"file": ("a.wav", wav, "audio/wav")},
                         data={"response_format": "json", "temperature": "0.0"})
        r.raise_for_status()
        return (r.json().get("text") or "").strip()


async def synthesize(text: str) -> bytes:
    async with httpx.AsyncClient(timeout=120) as c:
        r = await c.post(f"{config.PIPER_URL}/tts", json={"text": text})
        r.raise_for_status()
        return r.content
