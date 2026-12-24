"""Chat with the Hermes agent via an OpenAI-compatible API (/chat/completions)."""
import httpx
from collections import defaultdict
from . import config

SYSTEM = ("You are answering a user on a phone with a 2.4-inch screen. "
          "Keep answers short (<= 400 characters), plain text, no markdown or emoji.")
_hist = defaultdict(list)


async def chat(sid: str, message: str) -> str:
    h = _hist[sid]
    h.append({"role": "user", "content": message})
    del h[:-20]
    headers = {"Authorization": f"Bearer {config.HERMES_API_KEY}"} if config.HERMES_API_KEY else {}
    async with httpx.AsyncClient(timeout=180) as c:
        r = await c.post(f"{config.HERMES_BASE_URL}/chat/completions", headers=headers,
                         json={"model": config.HERMES_MODEL,
                               "messages": [{"role": "system", "content": SYSTEM}] + h})
        r.raise_for_status()
        answer = r.json()["choices"][0]["message"]["content"].strip()
    h.append({"role": "assistant", "content": answer})
    return answer


def reset(sid: str):
    _hist.pop(sid, None)
