"""Vault: passwords + TOTP.
ISOLATED service: container, Docker network and volume separate from the backend/MCP.
AES-256-GCM encryption at rest, key derived (scrypt) from the master password,
kept only in RAM during the session (never on disk)."""
import hashlib, hmac, ipaddress, json, mimetypes, os, secrets, sqlite3, string, time
from collections import defaultdict
from urllib.parse import parse_qs, unquote, urlparse

import pyotp
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel

mimetypes.add_type("application/x-web-app-manifest+json", ".webapp")
E = os.environ.get
DATA = E("DATA_DIR", "/vault-data")
HASH = E("VAULT_MASTER_PASSWORD_HASH", "")
SECRET = E("VAULT_SESSION_SECRET", "")
SECURE = E("COOKIE_SECURE", "true").lower() == "true"
DAYS = int(E("SESSION_DAYS", "90"))
COOKIE = "kaios_vault"
IDLE = int(E("VAULT_UNLOCK_MINUTES", "15")) * 60     # the in-RAM key expires after inactivity

if len(SECRET) < 32:
    raise RuntimeError("VAULT_SESSION_SECRET (>=32 chars) required")
signer = URLSafeTimedSerializer(SECRET, salt="kaios-vault")
os.makedirs(DATA, exist_ok=True)

# ───────── storage ─────────
db = sqlite3.connect(os.path.join(DATA, "vault.db"), check_same_thread=False)
db.execute("CREATE TABLE IF NOT EXISTS entries(id INTEGER PRIMARY KEY, kind TEXT, blob BLOB)")
db.commit()
SALT_FILE = os.path.join(DATA, "salt")
if not os.path.exists(SALT_FILE):
    with open(SALT_FILE, "wb") as f:
        f.write(os.urandom(16))
    os.chmod(SALT_FILE, 0o600)
SALT = open(SALT_FILE, "rb").read()

keys = {}   # sid -> (key, last_use)  — RAM only


def verify(pw: str) -> bool:
    try:
        _, n, r, p, salt, h = HASH.split("$")
        c = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(c.hex(), h)
    except Exception:
        return False


def derive(pw: str) -> bytes:
    return hashlib.scrypt(pw.encode(), salt=SALT, n=2 ** 15, r=8, p=1, dklen=32, maxmem=64 * 1024 * 1024)


def enc(key, obj) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, json.dumps(obj).encode(), b"kaios-vault-v1")


def dec(key, blob):
    return json.loads(AESGCM(key).decrypt(blob[:12], blob[12:], b"kaios-vault-v1"))


# ───────── auth ─────────
_TRUSTED = [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "::1/128", "10.0.0.0/8", "172.16.0.0/12",
                                              "192.168.0.0/16", "100.64.0.0/10", "fd00::/8")]


def client_ip(request: Request) -> str:
    """Real IP behind the tunnel: last X-Forwarded-For entry if the direct peer is an internal proxy."""
    peer = request.client.host if request.client else ""
    try:
        trusted = any(ipaddress.ip_address(peer) in n for n in _TRUSTED)
    except ValueError:
        trusted = False
    xff = request.headers.get("x-forwarded-for", "")
    return (xff.split(",")[-1].strip() or peer) if trusted and xff else peer

fails = defaultdict(list)


def session_key(request: Request):
    data = None
    try:
        data = signer.loads(request.headers.get("x-vault-token", ""), max_age=DAYS * 86400)
    except BadSignature:
        pass
    k = keys.get(data.get("sid")) if data else None
    if not k or time.time() - k[1] > IDLE:
        if data:
            keys.pop(data.get("sid"), None)
        raise HTTPException(401, "locked")
    keys[data["sid"]] = (k[0], time.time())
    return k[0]


class Login(BaseModel):
    password: str


class SmartGZip:
    """gzip for text responses (JS/CSS/JSON: ui.js 24 KB -> 8 KB over the phone's 4G), except excluded prefixes."""
    def __init__(self, app, skip=()):
        self.app, self.skip = app, tuple(skip)
        self.gz = GZipMiddleware(app, minimum_size=500)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and not scope["path"].startswith(self.skip):
            await self.gz(scope, receive, send)
        else:
            await self.app(scope, receive, send)


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SmartGZip, skip=("/api",))   # /tiles already PNG; vault: no gzip on /api


@app.middleware("http")
async def sec(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/api/login")
def login(body: Login, request: Request, response: Response):
    ip = client_ip(request) or "?"
    now = time.time()
    fails[ip] = [t for t in fails[ip] if now - t < 900]
    if len(fails[ip]) >= 5:
        raise HTTPException(429, "Too many attempts. Try again later.")
    if not HASH or not verify(body.password):
        fails[ip].append(now)
        time.sleep(1)
        raise HTTPException(401, "Wrong password")
    fails.pop(ip, None)
    sid = secrets.token_urlsafe(24)
    keys[sid] = (derive(body.password), now)
    # No cookie: the token is kept by the vault app (localStorage, specific to THIS origin) and sent back in a
    # header. The browser therefore never sends it to the backend, even if both share the same hostname.
    return {"ok": True, "token": signer.dumps({"sid": sid})}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    try:
        keys.pop(signer.loads(request.headers.get("x-vault-token", ""))["sid"], None)
    except Exception:
        pass
    return {"ok": True}


@app.get("/api/me")
def me(key=Depends(session_key)):
    return {"ok": True}


# ───────── entries ─────────
class Entry(BaseModel):
    kind: str            # "pw" | "totp"
    name: str
    user: str = ""
    password: str = ""
    notes: str = ""
    secret: str = ""     # base32 or otpauth:// URI


def parse_secret(raw: str):
    raw = raw.strip()
    if raw.startswith("otpauth://"):
        u = urlparse(raw)
        q = parse_qs(u.query)
        algo = q.get("algorithm", ["SHA1"])[0].upper().replace("-", "")
        if algo not in ("SHA1", "SHA256", "SHA512"):
            raise ValueError("algorithm")
        return {"secret": q["secret"][0].replace(" ", "").upper(),
                "digits": int(q.get("digits", ["6"])[0]), "period": int(q.get("period", ["30"])[0]),
                "algorithm": algo,
                "issuer": q.get("issuer", [unquote(u.path.lstrip("/")).split(":")[0]])[0]}
    return {"secret": raw.replace(" ", "").upper(), "digits": 6, "period": 30, "algorithm": "SHA1", "issuer": ""}


def totp_obj(d):
    return pyotp.TOTP(d["secret"], digits=d["digits"], interval=d["period"],
                      digest=getattr(hashlib, d.get("algorithm", "SHA1").lower()))


@app.get("/api/entries")
def list_entries(kind: str = None, key=Depends(session_key)):
    rows = db.execute("SELECT id, kind, blob FROM entries").fetchall()
    out = []
    for id_, k, blob in rows:
        if kind and k != kind:
            continue
        d = dec(key, blob)
        out.append({"id": id_, "kind": k, "name": d["name"], "user": d.get("user", "")})
    out.sort(key=lambda x: x["name"].lower())
    return out


@app.post("/api/entries")
def add_entry(e: Entry, key=Depends(session_key)):
    if e.kind not in ("pw", "totp") or not e.name.strip():
        raise HTTPException(400, "invalid")
    d = {"name": e.name.strip()}
    if e.kind == "pw":
        d.update(user=e.user, password=e.password, notes=e.notes)
    else:
        try:
            t = parse_secret(e.secret)
            totp_obj(t).now()
        except Exception:
            raise HTTPException(400, "invalid TOTP secret")
        d.update(t)
        d["user"] = e.user
    cur = db.execute("INSERT INTO entries(kind, blob) VALUES(?,?)", (e.kind, enc(key, d)))
    db.commit()
    return {"id": cur.lastrowid}


@app.get("/api/entries/{id_}")
def get_entry(id_: int, key=Depends(session_key)):
    row = db.execute("SELECT kind, blob FROM entries WHERE id=?", (id_,)).fetchone()
    if not row:
        raise HTTPException(404)
    d = dec(key, row[1])
    d.pop("secret", None)          # the TOTP secret NEVER goes back out to the phone
    return {"id": id_, "kind": row[0], **d}


@app.delete("/api/entries/{id_}")
def del_entry(id_: int, key=Depends(session_key)):
    db.execute("DELETE FROM entries WHERE id=?", (id_,))
    db.commit()
    return {"ok": True}


@app.get("/api/totp/{id_}")
def totp(id_: int, key=Depends(session_key)):
    row = db.execute("SELECT kind, blob FROM entries WHERE id=? AND kind='totp'", (id_,)).fetchone()
    if not row:
        raise HTTPException(404)
    d = dec(key, row[1])
    t = totp_obj(d)
    return {"name": d["name"], "code": t.now(), "next": t.at(time.time() + d["period"]),
            "remaining": d["period"] - int(time.time()) % d["period"], "period": d["period"]}


@app.get("/api/generate")
def generate(length: int = 16, symbols: bool = True, key=Depends(session_key)):
    alpha = string.ascii_letters + string.digits + ("-_.!?#%+=" if symbols else "")
    n = max(8, min(length, 64))
    return {"password": "".join(secrets.choice(alpha) for _ in range(n))}


app.mount("/shared", StaticFiles(directory=E("SHARED_DIR", "/srv/shared")), name="shared")
app.mount("/", StaticFiles(directory=E("WEB_DIR", "/srv/web"), html=True), name="web")
