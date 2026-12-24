#!/usr/bin/env python3
"""Quick test of a Beepad deployment (VeliBest, IDFM, maps, Vault; not Beeper nor Hermes).
Python 3 only, no dependencies. Passwords are prompted without echo and never displayed.
  python3 smoke_test.py https://<machine>.<tailnet>.ts.net
The vault is tested on port 8443 (Funnel); option --vault <url> for another address, --no-vault to skip it.
"""
import getpass, http.cookiejar, os, json, ssl, sys, time, urllib.error, urllib.parse, urllib.request

args = [a for a in sys.argv[1:] if not a.startswith("--")]
if not args:
    sys.exit("usage: python3 smoke_test.py https://<machine>.<tailnet>.ts.net [--vault URL] [--no-vault]")
BASE = args[0].rstrip("/").removesuffix("/beeper")
VAULT = None if "--no-vault" in sys.argv else (sys.argv[sys.argv.index("--vault") + 1].rstrip("/") if "--vault" in sys.argv
                                               else urllib.parse.urlsplit(BASE)._replace(netloc=urllib.parse.urlsplit(BASE).hostname + ":8443").geturl())
jar = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), urllib.request.HTTPSHandler(context=ssl.create_default_context()))
ok = fail = 0


def call(method, url, body=None, headers=None, raw=False):
    h = {"Content-Type": "application/json"} if body is not None else {}
    h.update(headers or {})
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h)
    t = time.time()
    try:
        r = op.open(req, timeout=60)
        data = r.read()
        return r.status, (data if raw else json.loads(data or b"null")), time.time() - t
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read()).get("detail")
        except Exception:
            detail = None
        return e.code, detail, time.time() - t
    except Exception as e:
        return 0, str(e), time.time() - t


def check(label, status, data, dt, cond=True, info=""):
    global ok, fail
    good = bool(200 <= status < 300 and cond)
    ok, fail = ok + good, fail + (not good)
    extra = info if good else (f"HTTP {status} {data!r}"[:160])
    print(f"  {'OK  ' if good else 'FAIL'} {label:<34} {dt * 1000:6.0f} ms  {extra}")
    return good


print(f"\n== Server {BASE}")
for path in ("/index.html", "/velibest/manifest.webapp", "/idfm/manifest.webapp", "/shared/ui.js", "/shared/icons/idfm-56.png"):
    s, d, dt = call("GET", BASE + path, raw=True)
    check("GET " + path, s, None, dt, info=f"{len(d) if isinstance(d, bytes) else 0} bytes")

print("\n== Login (apps password)")
s, d, dt = call("POST", BASE + "/api/login", {"password": os.environ.get("KAIOS_PW") or getpass.getpass("  Apps password: ")})
if not check("login", s, d, dt):
    sys.exit("  Login refused: stopping.")
if d and d.get("secure_cookie") and BASE.startswith("http:"):
    print("  WARNING: Secure cookie over http:// -> the browser will refuse it (COOKIE_SECURE=false or HTTPS)")
s, d, dt = call("GET", BASE + "/api/me")
check("session (/api/me)", s, d, dt)

print("\n== VeliBest")
s, d, dt = call("GET", BASE + "/api/velib/nearby?lat=48.8566&lon=2.3522&limit=5")
st = (d or {}).get("stations", []) if isinstance(d, dict) else []
check("nearby stations", s, d, dt, len(st) > 0, f"{len(st)} stations")
s, d, dt = call("GET", BASE + "/api/velib/search?q=republique")
st = (d or {}).get("stations", []) if isinstance(d, dict) else []
if check("search 'republique'", s, d, dt, len(st) > 0, f"{len(st)} results"):
    sid = urllib.parse.quote(str(st[0]["id"]))
    s, d2, dt = call("GET", f"{BASE}/api/velib/station/{sid}")
    check("station detail", s, d2, dt)
    s, d3, dt = call("GET", f"{BASE}/api/velib/station/{sid}/bikes")
    check("station bikes", s, d3, dt, info=f"{len(d3) if isinstance(d3, list) else len((d3 or {}).get('bikes', [])) if isinstance(d3, dict) else 0} bikes")

print("\n== IDFM")
s, d, dt = call("GET", BASE + "/api/idfm/types")
check("transport types", s, d, dt)
s, d, dt = call("GET", BASE + "/api/idfm/search?q=chatelet")
stop_a = d[0]["id"] if s == 200 and isinstance(d, list) and d else None
check("search 'chatelet'", s, d, dt, bool(stop_a), f"{len(d) if isinstance(d, list) else 0} stops")
s, d, dt = call("GET", BASE + "/api/idfm/search?q=saint-lazare")
stop_b = d[0]["id"] if s == 200 and isinstance(d, list) and d else None
check("search 'saint-lazare'", s, d, dt, bool(stop_b))
if stop_a:
    s, d, dt = call("GET", f"{BASE}/api/idfm/departures?stop_id={urllib.parse.quote(stop_a)}&minutes=60")
    check("next departures (PRIM key)", s, d, dt, info=f"{len((d or {}).get('departures', [])) if isinstance(d, dict) else 0} departures")
if stop_a and stop_b:
    s, d, dt = call("GET", f"{BASE}/api/idfm/journeys?from={urllib.parse.quote(stop_b)}&to={urllib.parse.quote(stop_a)}&count=2")
    check("route St-Lazare > Chatelet", s, d, dt)
s, d, dt = call("GET", BASE + "/api/idfm/nearby?lat=48.8566&lon=2.3522")
check("nearby stops", s, d, dt)

print("\n== Maps")
s, d, dt = call("GET", BASE + "/tiles/14/8299/5636.png", raw=True)
check("map tile", s, None, dt, isinstance(d, bytes) and d[:4] == b"\x89PNG", f"{len(d) if isinstance(d, bytes) else 0} bytes")

if VAULT:
    print(f"\n== Vault {VAULT}")
    s, d, dt = call("GET", VAULT + "/manifest.webapp", raw=True)
    if not check("vault manifest", s, None, dt):
        print("  (vault not published? rerun with --no-vault or --vault <url>)")
    else:
        s, d, dt = call("POST", VAULT + "/api/login", {"password": os.environ.get("KAIOS_VAULT_PW") or getpass.getpass("  Vault password (Enter = skip): ") or "-"})
        if check("vault login", s, d, dt, isinstance(d, dict) and d.get("token")):
            H = {"X-Vault-Token": d["token"]}
            s, d, dt = call("GET", VAULT + "/api/me", headers=H)
            check("vault session", s, d, dt)
            s, d, dt = call("GET", VAULT + "/api/entries", headers=H)
            check("entries list", s, d, dt, info=f"{len(d) if isinstance(d, list) else 0} entries (content not shown)")
            s, d, dt = call("GET", VAULT + "/api/generate?length=20", headers=H)
            check("password generator", s, d, dt, isinstance(d, dict) and len(d.get("password", "")) == 20)

print(f"\n== Result: {ok} OK, {fail} FAIL\n")
sys.exit(1 if fail else 0)
