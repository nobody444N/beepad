"""Master password hash (scrypt), signed cookies, rate limit."""
import hashlib, hmac, ipaddress, os, secrets, time
from collections import defaultdict

from itsdangerous import BadSignature, URLSafeTimedSerializer


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    n, r, p = 2 ** 14, 8, 1
    h = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${salt.hex()}${h.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, h = stored.split("$")
        calc = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt),
                              n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(calc.hex(), h)
    except Exception:
        return False


class Signer:
    def __init__(self, secret: str, salt: str, max_age: int):
        if len(secret) < 32:
            raise RuntimeError("SESSION_SECRET too short (>= 32 characters)")
        self.s = URLSafeTimedSerializer(secret, salt=salt)
        self.max_age = max_age

    def make(self, payload: dict) -> str:
        return self.s.dumps(payload)

    def read(self, token: str):
        try:
            return self.s.loads(token, max_age=self.max_age)
        except (BadSignature, Exception):
            return None


class RateLimiter:
    """5 failures / 15 min / IP."""
    def __init__(self, limit=5, window=900):
        self.limit, self.window = limit, window
        self.fails = defaultdict(list)

    def blocked(self, ip):
        now = time.time()
        self.fails[ip] = [t for t in self.fails[ip] if now - t < self.window]
        return len(self.fails[ip]) >= self.limit

    def fail(self, ip):
        self.fails[ip].append(time.time())

    def reset(self, ip):
        self.fails.pop(ip, None)


def new_sid() -> str:
    return secrets.token_urlsafe(24)


_TRUSTED = [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "::1/128", "10.0.0.0/8", "172.16.0.0/12",
                                              "192.168.0.0/16", "100.64.0.0/10", "fd00::/8")]


def client_ip(request) -> str:
    """Real client IP. Behind the tunnel (Tailscale Funnel), the direct peer is the tunnel container:
    we then read the LAST X-Forwarded-For entry (added by the tunnel, not forgeable by the client)."""
    peer = request.client.host if request.client else ""
    try:
        trusted = any(ipaddress.ip_address(peer) in n for n in _TRUSTED)
    except ValueError:
        trusted = False
    xff = request.headers.get("x-forwarded-for", "")
    if trusted and xff:
        return xff.split(",")[-1].strip() or peer
    return peer
