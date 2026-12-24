"""Mini HTTP server around the Piper binary: POST /tts {"text": "..."} -> audio/wav  (standard library only)"""
import json, os, subprocess, tempfile, threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VOICE = os.environ.get("PIPER_VOICE", "en_US-lessac-medium")
VDIR = "/voices"
# Recent voices (piper 1.5 format) have multi-character phonemes this binary (2023.11.14) cannot read:
# so the voices revision is pinned to the v1.0.0 tag.
REV = os.environ.get("PIPER_VOICES_REV", "v1.0.0")
PIPER = "/opt/piper/piper"
lock = threading.Lock()


def ensure_voice():
    os.makedirs(VDIR, exist_ok=True)
    name, quality = VOICE.rsplit("-", 1)
    locale, speaker = name.split("-", 1)
    base = (f"https://huggingface.co/rhasspy/piper-voices/resolve/{REV}/"
            f"{VOICE.split('_', 1)[0]}/{locale}/{speaker}/{quality}/{VOICE}")
    for ext in (".onnx", ".onnx.json"):
        p = os.path.join(VDIR, VOICE + ext)
        if not os.path.exists(p):
            urllib.request.urlretrieve(base + ext, p + ".tmp")
            os.replace(p + ".tmp", p)
    return os.path.join(VDIR, VOICE + ".onnx")


def synth(text):
    model = ensure_voice()
    fd, out = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        with lock:                                   # one Piper process at a time (memory)
            subprocess.run([PIPER, "--model", model, "--espeak_data", "/opt/piper/espeak-ng-data",
                            "--output_file", out], input=text.encode(), check=True, timeout=120,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with open(out, "rb") as f:
            return f.read()
    finally:
        os.unlink(out)


class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send(200, b'{"ok": true}', "application/json") if self.path == "/health" else self._send(404, b"", "text/plain")

    def do_POST(self):
        if self.path != "/tts":
            return self._send(404, b"", "text/plain")
        try:
            n = int(self.headers.get("Content-Length", "0"))
            text = (json.loads(self.rfile.read(min(n, 20000))).get("text") or "").strip()[:1500]
            if not text:
                return self._send(400, b'{"detail": "empty"}', "application/json")
            self._send(200, synth(text), "audio/wav")
        except Exception as e:
            self._send(500, json.dumps({"detail": str(e)[:200]}).encode(), "application/json")

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 5000), H).serve_forever()
