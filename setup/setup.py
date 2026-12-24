#!/usr/bin/env python3
"""Setup wizard, to run ONCE:

    docker compose --profile setup run --rm setup

Steps (each can be skipped, and can be re-run at will):
  1. secrets & master passwords        -> .env
  2. external APIs (IDFM PRIM, Hermes) -> .env   (with a key test)
  3. Matrix / Beeper account           -> .env   (login is done here, the password is NEVER stored)
  4. free Internet access via Tailscale Funnel (HTTPS, 2 names: apps and vault) -> .env
  5. import Proton Pass passwords (unencrypted CSV or JSON) -> vault
  6. import 2FAS (.2fas, encrypted or not)                  -> vault

Isolation: this tool only runs on demand (profile "setup"). It talks to the vault
only through its HTTP API, using the vault password you type here.
"""
import argparse, base64, csv, getpass, glob, hashlib, json, os, re, secrets, sys
from urllib.parse import quote

import httpx

ENV_PATH = os.environ.get("ENV_FILE", "/work/.env")
IMPORT_DIR = os.environ.get("IMPORT_DIR", "/import")
VAULT_URL = os.environ.get("VAULT_URL", "http://vault:8081")


# ───────────────────────── utilities ─────────────────────────
def say(msg=""):
    print(msg, flush=True)


def ask(label, default="", secret=False):
    suffix = f" [{default}]" if default and not secret else ""
    try:
        v = (getpass.getpass if secret else input)(f"{label}{suffix}: ")
    except EOFError:
        sys.exit("\nInteractive input required: run with `docker compose --profile setup run --rm setup` (TTY).")
    v = v.strip()
    return v or default


def yes(label, default=True):
    d = "Y/n" if default else "y/N"
    v = input(f"{label} [{d}]: ").strip().lower()
    return default if not v else v in ("y", "yes", "o", "oui")


def hash_password(password: str) -> str:
    """Same format as backend/app/security.py and vault/app/main.py (scrypt)."""
    salt = os.urandom(16)
    n, r, p = 2 ** 14, 8, 1
    h = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${salt.hex()}${h.hex()}"


def ask_new_password(label):
    while True:
        a = ask(label, secret=True)
        if len(a) < 8:
            say("  8 characters minimum.")
            continue
        if a == ask("Confirm", secret=True):
            return a
        say("  They do not match, try again.")


# ───────────────────────── .env file ─────────────────────────
class EnvFile:
    def __init__(self, path):
        self.path = path
        self.lines = open(path, encoding="utf-8").read().splitlines() if os.path.isfile(path) else []

    def get(self, key, default=""):
        for ln in self.lines:
            m = re.match(rf"^\s*{re.escape(key)}\s*=(.*)$", ln)
            if m:
                v = m.group(1).strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
                    v = v[1:-1]
                return v.replace("$$", "$")
        return default

    def set(self, key, value):
        # single quotes: docker compose does not interpolate the "$" in scrypt hashes
        new = f"{key}='{value}'"
        for i, ln in enumerate(self.lines):
            if re.match(rf"^\s*{re.escape(key)}\s*=", ln):
                self.lines[i] = new
                return
        self.lines.append(new)

    def save(self):
        if os.path.isdir(self.path):
            sys.exit(f"{self.path} is a directory: create the file first (touch .env) then re-run.")
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(self.lines) + "\n")
        os.chmod(tmp, 0o600)
        try:
            os.replace(tmp, self.path)
        except OSError:                      # mounted file: cannot be replaced, write in place
            with open(self.path, "w", encoding="utf-8") as f:
                f.write("\n".join(self.lines) + "\n")
            os.remove(tmp)


# ───────────────────────── 1. secrets ─────────────────────────
def step_secrets(env: EnvFile):
    say("\n== 1/6  Master passwords & secrets ==")
    if env.get("MASTER_PASSWORD_HASH") and not yes("A master password already exists. Replace it?", False):
        say("  kept.")
    else:
        env.set("MASTER_PASSWORD_HASH", hash_password(ask_new_password("Master password for the apps (Beeper/Hermes/VeliBest/IDFM)")))
    if env.get("VAULT_MASTER_PASSWORD_HASH") and not yes("A vault password already exists. Replace it?\n"
                                                         "  (WARNING: content that is already encrypted would become unreadable)", False):
        say("  kept.")
    else:
        say("  The vault has its own password, DIFFERENT from the previous one (isolation).")
        env.set("VAULT_MASTER_PASSWORD_HASH", hash_password(ask_new_password("Vault password")))
    for key, n in (("SESSION_SECRET", 48), ("VAULT_SESSION_SECRET", 48), ("MCP_TOKEN", 32), ("INTERNAL_TOKEN", 32)):
        if len(env.get(key)) < 16:
            env.set(key, secrets.token_urlsafe(n))
            say(f"  {key} generated.")
    if not env.get("COOKIE_SECURE"):
        env.set("COOKIE_SECURE", "true" if yes("Access over HTTPS (reverse proxy)? Otherwise the Secure cookie blocks login", True) else "false")
    env.save()


# ───────────────────────── 2. APIs ─────────────────────────
def step_apis(env: EnvFile):
    say("\n== 2/6  External APIs ==")
    # IDFM PRIM
    say("IDFM (next departures): free key at https://prim.iledefrance-mobilites.fr (\"My account > My tokens\").")
    key = ask("IDFM PRIM key (empty = skip)", env.get("IDFM_PRIM_KEY"), secret=True)
    if key:
        try:
            r = httpx.get("https://prim.iledefrance-mobilites.fr/marketplace/v2/navitia/stop_points/"
                          "stop_point:IDFM:21959/departures", params={"count": 1}, headers={"apikey": key}, timeout=20)
            say("  key accepted." if r.status_code == 200 else f"  WARNING: HTTP {r.status_code} (key rejected or quota?) - saved anyway.")
        except Exception as e:
            say(f"  test failed ({e}) - saved anyway.")
        env.set("IDFM_PRIM_KEY", key)
    # Hermes
    say("\nHermes (AI agent, OpenAI-compatible /chat/completions API).")
    base = ask("Hermes URL (e.g. http://host.docker.internal:8642/v1; empty = skip)", env.get("HERMES_BASE_URL"))
    if base:
        k = ask("Hermes API key (empty = none)", env.get("HERMES_API_KEY"), secret=True)
        model = ask("Model name", env.get("HERMES_MODEL") or "hermes-agent")
        try:
            r = httpx.get(base.rstrip("/") + "/models", headers={"Authorization": f"Bearer {k}"} if k else {}, timeout=10)
            say("  Hermes reachable." if r.status_code < 400 else f"  Hermes answers HTTP {r.status_code}.")
        except Exception as e:
            say(f"  Hermes unreachable from this container ({e}) - normal if the URL is only valid from the backend.")
        env.set("HERMES_BASE_URL", base.rstrip("/"))
        env.set("HERMES_API_KEY", k)
        env.set("HERMES_MODEL", model)
    # Default position
    if yes("\nSet your \"home\" position (starting point of the maps)?", False):
        env.set("HOME_LAT", ask("Latitude", env.get("HOME_LAT") or "48.8566"))
        env.set("HOME_LON", ask("Longitude", env.get("HOME_LON") or "2.3522"))
    env.save()


# ───────────────────────── 3. Matrix / Beeper ─────────────────────────
def matrix_password_login(hs, user, password):
    r = httpx.post(f"{hs}/_matrix/client/v3/login", timeout=30, json={
        "type": "m.login.password", "identifier": {"type": "m.id.user", "user": user},
        "password": password, "initial_device_display_name": "BEEPAD"})
    r.raise_for_status()
    return r.json()


def beeper_login(email):
    """Beeper login by e-mail code (unofficial API), then JWT -> Matrix token exchange."""
    h = {"Authorization": "Bearer BEEPER-PRIVATE-API-PLEASE-DONT-USE"}
    api = "https://api.beeper.com"
    req = httpx.post(f"{api}/user/login", headers=h, json={}, timeout=30)
    req.raise_for_status()
    rid = req.json()["request"]
    # Beeper rejects unknown clients ("old-client-login-disabled"): we identify as bbctl, the official tool
    ident = {"appType": "bbctl", "onlyExistingAccounts": True}
    httpx.post(f"{api}/user/login/email", headers=h, json={"request": rid, "email": email, **ident}, timeout=30).raise_for_status()
    say("  A code has just been sent by e-mail.")
    code = ask("Code received")
    r = httpx.post(f"{api}/user/login/response", headers=h, json={"request": rid, "response": code, **ident}, timeout=30)
    r.raise_for_status()
    jwt = r.json().get("token") or r.json().get("loginToken")
    m = httpx.post("https://matrix.beeper.com/_matrix/client/v3/login", timeout=30, json={
        "type": "org.matrix.login.jwt", "token": jwt, "initial_device_display_name": "github.com/beeper/bridge-manager"})
    m.raise_for_status()
    return "https://matrix.beeper.com", m.json()


def step_matrix(env: EnvFile):
    say("\n== 3/6  Matrix / Beeper account ==")
    say("  1) Beeper (e-mail code login)\n  2) Regular Matrix server (user ID + password)\n  3) Skip")
    c = ask("Choice", "3")
    if c not in ("1", "2"):
        return
    try:
        if c == "1":
            hs, data = beeper_login(ask("Beeper account e-mail"))
        else:
            hs = ask("Matrix server (e.g. https://matrix.example.org)", env.get("MATRIX_HOMESERVER")).rstrip("/")
            data = matrix_password_login(hs, ask("User ID (@me:server or short name)", env.get("MATRIX_USER")),
                                         ask("Matrix password (not stored)", secret=True))
    except httpx.HTTPStatusError as e:
        say(f"  Login failed: HTTP {e.response.status_code} {e.response.text[:200]}")
        return
    except Exception as e:
        say(f"  Login failed: {e}")
        return
    env.set("MATRIX_HOMESERVER", hs)
    env.set("MATRIX_USER", data["user_id"])
    env.set("MATRIX_ACCESS_TOKEN", data["access_token"])
    env.set("MATRIX_DEVICE_ID", data["device_id"])
    env.set("MATRIX_PASSWORD", "")
    say(f"  Logged in as {data['user_id']} (device {data['device_id']}).")
    if yes("Do you have an Element key export (encrypted history) to import?", False):
        env.set("MATRIX_KEYS_PASSPHRASE", ask("Export passphrase", secret=True))
        say("  Copy the file to ./data/backend/matrix/element-keys.txt: it will be imported at next startup.")
    env.save()
    say("  To read encrypted messages from other devices, verify this session from Beeper/Element (see README).")


# ───────────────────────── 4. Tailscale Funnel (already installed on the Umbrel) ─────────────────────────
def step_tailscale(env: EnvFile):
    say("\n== 4/6  Internet access: Tailscale Funnel (the one already installed on the Umbrel) ==")
    bp, vp = env.get("BACKEND_PORT") or "8080", env.get("VAULT_PORT") or "8081"
    env.set("COOKIE_SECURE", "true")                # the tunnel serves HTTPS
    env.save()
    say(f"""  No extra Tailscale container: we publish the project ports with Funnel, on the Umbrel.
  Prerequisites (console https://login.tailscale.com): DNS > MagicDNS + "HTTPS Certificates" enabled.

  Run on the Umbrel (SSH), where Tailscale runs:
    sudo tailscale funnel --bg --https=443  http://127.0.0.1:{bp}     # apps   -> https://<machine>.<tailnet>.ts.net
    sudo tailscale funnel --bg --https=8443 http://127.0.0.1:{vp}     # vault  -> https://<machine>.<tailnet>.ts.net:8443
    tailscale funnel status                                            # check + get the exact address

  If Tailscale is an Umbrel app (container) rather than installed on the system, prefix with
    sudo docker exec -it <tailscale-container-name>   (find it with: docker ps | grep -i tailscale)
  and replace 127.0.0.1 with the Umbrel's LAN IP (the container does not see the host's localhost).
  Tailscale CLI < 1.52: different syntax (`tailscale funnel 443 on`) - update Tailscale.

  On the phone, first open the address in the browser (certificate accepted?), then install the apps:
    https://<machine>.<tailnet>.ts.net/beeper/manifest.webapp   (same for hermes, velibest, idfm)
    https://<machine>.<tailnet>.ts.net:8443/manifest.webapp     (vault)
  Do NOT publish the MCP port (8765): Hermes connects to it locally.""")


# ───────────────────────── import parsers ─────────────────────────
def otpauth(secret, issuer="", account="", digits=6, period=30, algo="SHA1"):
    label = quote(f"{issuer}:{account}" if issuer else (account or "x"))
    return (f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}"
            f"&digits={digits}&period={period}&algorithm={algo}")


def parse_proton_csv(path):
    out, skipped = [], 0
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
            typ = row.get("type", "login") or "login"
            name = row.get("name") or row.get("url") or "(unnamed)"
            if typ == "login":
                user = row.get("username") or row.get("email", "")
                notes = "\n".join(x for x in (row.get("url"), row.get("note")) if x)
                out.append(("pw", name, user, row.get("password", ""), notes))
                if row.get("totp"):
                    out.append(("totp", name, user, row["totp"], ""))
            elif typ == "note":
                out.append(("pw", name, "", "", row.get("note", "")))
            else:
                skipped += 1
    return out, skipped


def parse_proton_json(path):
    data = json.load(open(path, encoding="utf-8"))
    if data.get("encrypted"):
        sys.exit("Encrypted Proton export (PGP) not supported: redo the export choosing \"unencrypted\" (CSV or JSON).")
    out, skipped = [], 0
    vaults = data.get("vaults", {})
    vaults = vaults.values() if isinstance(vaults, dict) else vaults
    for v in vaults:
        for it in v.get("items", []):
            d = it.get("data", {})
            meta, content, typ = d.get("metadata", {}), d.get("content", {}), d.get("type", "login")
            name = meta.get("name") or "(unnamed)"
            if typ == "login":
                user = content.get("itemUsername") or content.get("itemEmail", "")
                notes = "\n".join(x for x in ((content.get("urls") or [""])[0], meta.get("note", "")) if x)
                out.append(("pw", name, user, content.get("password", ""), notes))
                totp = content.get("totpUri", "")
                if totp:
                    out.append(("totp", name, user, totp, ""))
            elif typ == "note":
                out.append(("pw", name, "", "", meta.get("note", "")))
            else:
                skipped += 1
    return out, skipped


def parse_proton(path):
    return parse_proton_json(path) if path.lower().endswith(".json") else parse_proton_csv(path)


def decrypt_2fas(blob, password):
    """servicesEncrypted = base64(data+GCM tag) : base64(salt) : base64(iv) ; PBKDF2-SHA256 10000 it."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    data, salt, iv = (base64.b64decode(p) for p in blob.split(":")[:3])
    key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=10000).derive(password.encode())
    return json.loads(AESGCM(key).decrypt(iv, data, None))


def parse_2fas(path, password=None):
    doc = json.load(open(path, encoding="utf-8"))
    services = doc.get("services")
    if not services and doc.get("servicesEncrypted"):
        if password is None:
            password = ask("2FAS backup password", secret=True)
        try:
            services = decrypt_2fas(doc["servicesEncrypted"], password)
        except Exception:
            sys.exit("Cannot decrypt 2FAS backup (wrong password or unexpected format).")
    out, skipped = [], 0
    for s in services or []:
        otp = s.get("otp", {}) or {}
        ttype = (otp.get("tokenType") or "TOTP").upper()
        secret = (s.get("secret") or "").replace(" ", "")
        algo = (otp.get("algorithm") or "SHA1").upper()
        if ttype != "TOTP" or not secret or algo not in ("SHA1", "SHA256", "SHA512"):
            skipped += 1                       # HOTP / Steam / exotic algorithm: unsupported
            continue
        name = s.get("name") or otp.get("issuer") or "(unnamed)"
        account = otp.get("account") or otp.get("label") or ""
        out.append(("totp", name, account,
                    otpauth(secret, otp.get("issuer") or name, account, otp.get("digits") or 6, otp.get("period") or 30, algo), ""))
    return out, skipped


# ───────────────────────── vault client ─────────────────────────
class Vault:
    def __init__(self, url):
        self.c = httpx.Client(base_url=url, timeout=30)
        self.token = None

    def login(self, password):
        r = self.c.post("/api/login", json={"password": password})
        if r.status_code == 429:
            sys.exit("Too many attempts, wait 15 min.")
        if r.status_code != 200:
            return False
        self.token = r.json()["token"]          # the vault uses no cookie: token in a header
        return True

    def req(self, method, path, **kw):
        return self.c.request(method, path, headers={"X-Vault-Token": self.token}, **kw)

    def existing(self):
        r = self.req("GET", "/api/entries")
        r.raise_for_status()
        return {(e["kind"], e["name"].lower(), (e.get("user") or "").lower()) for e in r.json()}

    def add(self, kind, name, user, secret_or_pw, notes):
        body = {"kind": kind, "name": name, "user": user, "notes": notes}
        body["secret" if kind == "totp" else "password"] = secret_or_pw
        return self.req("POST", "/api/entries", json=body)


def import_entries(entries, dry):
    if not entries:
        return
    if dry:
        say(f"  (dry-run) {len(entries)} entries ready, nothing sent.")
        return
    vault = connect_vault()
    have = vault.existing()
    added = dup = bad = 0
    for kind, name, user, val, notes in entries:
        k = (kind, name.lower(), (user or "").lower())
        if k in have:
            dup += 1
            continue
        r = vault.add(kind, name, user, val, notes)
        if r.status_code == 200:
            added += 1
            have.add(k)
        else:
            bad += 1
            say(f"  rejected: {name} ({kind}) - {r.status_code} {r.text[:80]}")
    say(f"  added: {added} · already present: {dup} · rejected: {bad}")


_vault = None


def connect_vault():
    global _vault
    if _vault:
        return _vault
    v = Vault(VAULT_URL)
    for _ in range(3):
        try:
            ok = v.login(ask("Vault password", secret=True))
        except httpx.HTTPError as e:
            sys.exit(f"Vault unreachable at {VAULT_URL} ({e}). Run first: docker compose up -d vault")
        if ok:
            _vault = v
            return v
        say("  incorrect.")
    sys.exit("Failed to log in to the vault.")


def find_files(patterns):
    out = []
    for p in patterns:
        out += glob.glob(os.path.join(IMPORT_DIR, p))
    return sorted(set(out))


def choose_file(kind, patterns, explicit=None):
    files = [explicit] if explicit else find_files(patterns)
    if not files:
        say(f"  No {kind} file found in ./import/ (formats: {', '.join(patterns)}). Step skipped.")
        return None
    if len(files) == 1:
        return files[0] if yes(f"Import {os.path.basename(files[0])}?") else None
    for i, f in enumerate(files, 1):
        say(f"  {i}) {os.path.basename(f)}")
    n = ask("Number (empty = skip)")
    return files[int(n) - 1] if n.isdigit() and 1 <= int(n) <= len(files) else None


def step_proton(args):
    say("\n== 5/6  Proton Pass import ==")
    say("  In Proton Pass: Settings > Export > UNENCRYPTED CSV (or JSON) format,\n"
        "  then drop the file in ./import/ . Delete it (shred) when done.")
    f = choose_file("Proton", ["*.csv", "*.json"], args.proton)
    if f:
        entries, skipped = parse_proton(f)
        say(f"  {len(entries)} entries read" + (f" ({skipped} skipped: cards/identities/aliases)" if skipped else ""))
        import_entries(entries, args.dry_run)


def step_2fas(args):
    say("\n== 6/6  2FAS import ==")
    say("  In 2FAS: Settings > Backup > Export -> .2fas file, dropped in ./import/")
    f = choose_file("2FAS", ["*.2fas", "*.json"], args.twofas)
    if f:
        entries, skipped = parse_2fas(f)
        say(f"  {len(entries)} TOTP codes read" + (f" ({skipped} skipped: HOTP/Steam/unsupported algorithm)" if skipped else ""))
        import_entries(entries, args.dry_run)


def show_mcp(env: EnvFile):
    tok = env.get("MCP_TOKEN")
    if not tok:
        return
    port = env.get("MCP_PORT") or "8765"
    say("\n== MCP connection for Hermes ==")
    say(f"  URL    : http://<Umbrel-IP>:{port}/mcp   (from Hermes on the same host: http://localhost:{port}/mcp)")
    say(f"  Header : Authorization: Bearer {tok}")
    say("  Example block to add to Hermes' MCP config (adapt to its format):")
    say(json.dumps({"mcpServers": {"kaios": {"url": f"http://localhost:{port}/mcp",
                                              "headers": {"Authorization": f"Bearer {tok}"}}}}, indent=2))
    say("  Tools: Beeper (list/read/reply), VeliBest, IDFM, diagnostics. No access to the vault.")


# ───────────────────────── main ─────────────────────────
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", choices=["secrets", "api", "matrix", "tailscale", "proton", "2fas"], action="append",
                    help="run only this step (repeatable)")
    ap.add_argument("--proton", help="path to the Proton file (otherwise looked up in /import)")
    ap.add_argument("--twofas", help="path to the .2fas file (otherwise looked up in /import)")
    ap.add_argument("--dry-run", action="store_true", help="parse imports without writing to the vault")
    args = ap.parse_args()
    steps = args.only or ["secrets", "api", "matrix", "tailscale", "proton", "2fas"]
    env = EnvFile(ENV_PATH)
    say(f"Configuration file: {ENV_PATH}")
    if "secrets" in steps and yes("\nStep 1/6: secrets and master passwords?"):
        step_secrets(env)
    if "api" in steps and yes("\nStep 2/6: APIs (IDFM, Hermes)?"):
        step_apis(env)
    if "matrix" in steps and yes("\nStep 3/6: Matrix / Beeper account?"):
        step_matrix(env)
    if "tailscale" in steps and yes("\nStep 4/6: Internet access (Tailscale Funnel)?"):
        step_tailscale(env)
    if "proton" in steps and yes("\nStep 5/6: Proton Pass import?"):
        step_proton(args)
    if "2fas" in steps and yes("\nStep 6/6: 2FAS import?"):
        step_2fas(args)
    show_mcp(env)
    say("\nDone. Apply with:  docker compose up -d --build")
    say("Remember to delete the export files from ./import/ (they contain your secrets in clear text).")


if __name__ == "__main__":
    main()
