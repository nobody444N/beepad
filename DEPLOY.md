# Deploying Beepad on a home server (Umbrel or any Docker host)

Step-by-step guide, from the archive to the phone. To understand the project: [README.md](README.md).

Expected time: 30 to 45 min (the first build compiles whisper.cpp: 5 to 15 min on a mini-PC, much more on a Raspberry Pi).

## 0. Overview

| Service | Role | Host port (default) | Volume |
|---|---|---|---|
| `backend` | KaiOS web apps + API + Beeper (Matrix E2EE) + Hermes + VeliBest + IDFM + maps + **MCP** | `8080` (apps), `127.0.0.1:8765` (MCP) | `./data/backend` |
| `vault` | passwords + 2FA vault, **isolated** from the rest | `8081` | `./data/vault` |
| `whisper` | speech → text | internal | `./data/whisper` (57 MB model) |
| `piper` | text → speech | internal | `./data/piper` (63 MB voice) |
| `setup` | setup wizard, **on demand** | — | `.env`, `./import` |

Everything runs in Docker, separately, **next to** Umbrel (not in its app store). Nothing touches your existing Umbrel apps.

## 1. Server prerequisites

Log in over SSH (for example `ssh umbrel@umbrel.local`, the Umbrel default; the password is the one of your Umbrel dashboard).

```bash
docker compose version          # must show v2.x (included in umbrelOS)
uname -m                        # x86_64 or aarch64: both are supported
df -h /home                     # ≥ 3 GB free during the build (≈ 1 GB afterwards)
free -h                         # ≥ 2 GB of free RAM (whisper compilation)
sudo ss -ltnp | grep -E ':(8080|8081|8765)\b'   # must be empty, otherwise change the ports (§3, BACKEND_PORT…)
```

Port `8080` is often taken on Umbrel: if `ss` shows it, use for example `BACKEND_PORT=8090` in `.env` and adapt the Funnel commands (§6).

You also need:
- **Beeper**: your account and your **recovery code** (Beeper → Settings → Security → recovery code). Without it, messages are not sent (§4).
- **IDFM PRIM key** (free, prim.iledefrance-mobilites.fr) for the next departures. Optional.
- **Hermes**: the URL of its OpenAI-compatible API (`…/v1`) and its key. Optional.
- **Tailscale** already installed on the server, with *MagicDNS* and *HTTPS Certificates* enabled in the Tailscale console (§6).

## 2. Copy and unpack the project

On your PC (WSL), in the project folder:

```bash
./tools/make_release.sh                      # -> dist/beepad-YYYYMMDD.tar.gz (no secrets, no data)
scp dist/beepad-*.tar.gz umbrel@umbrel.local:~/
```

On the server:

```bash
cd ~ && tar xzf beepad-*.tar.gz && cd kaios
touch .env && mkdir -p data/backend data/vault data/whisper data/piper import
sudo chown -R 1000:1000 data                 # backend and vault run as UID 1000
```

The `certs/` folder is intentionally empty (it is only for corporate networks whose proxy rewrites TLS: not needed at home).

## 3. Guided configuration

First pass: secrets, master passwords, APIs, Beeper.

```bash
docker compose --profile setup run --rm setup --only secrets --only api --only matrix --only tailscale
```

Good to know:
- **Choose two strong, different master passwords** (≥ 12 characters): one for the apps, one for the vault. Once online through Funnel, it is the only barrier.
- Beeper: the wizard asks for your e-mail, then the **code received by e-mail**. It only keeps the access token (never your password).
- Everything is written to `.env` (permissions 600). **Back this file up** (§8): it contains the tokens.
- Optional `.env` values (ports, GPU, speech…): see `.env.example`, where `BACKEND_BIND`, `VAULT_BIND`, `MCP_BIND` and the other tunables appear commented out with their defaults. Values containing `$` (hashes) are wrapped in single quotes.

Network binding:
- `BACKEND_BIND=127.0.0.1` in `.env` if you use Funnel **only** (the service is then not reachable from your LAN). Keep `0.0.0.0` to test from the phone over wifi.
- `MCP_BIND` defaults to `127.0.0.1`: the MCP is only reachable from the server. If Hermes runs in a Docker container, set the Docker bridge IP (`docker network inspect bridge | grep Gateway`, often `172.17.0.1`) or `0.0.0.0` **with the firewall closed** on that port. **Never publish 8765 to the Internet.**

## 4. Start and authorize Beeper

```bash
docker compose up -d --build        # first time: 10 to 20 min
docker compose ps                   # backend, vault, whisper, piper: "running"
docker compose logs -f backend      # wait for "Application startup complete" (Ctrl-C to quit)
```

The initial Beeper sync takes ~2 minutes (several hundred rooms).

**Mandatory, once**: make the server's device "trusted", otherwise Beeper answers "your device is not trusted" when sending:

```bash
docker compose exec backend python -m app.trust_cli
```

Paste your **recovery code** (hidden input, nothing is stored). Expected result: signed device "YES", "backup found", thousands of keys imported. Old history whose key is in no backup stays `[encrypted message]`: this is normal. New messages are readable.

Quick checks:

```bash
curl -s -o /dev/null -w "apps  %{http_code}\n"  http://127.0.0.1:8080/index.html      # 200
curl -s -o /dev/null -w "vault %{http_code}\n"  http://127.0.0.1:8081/manifest.webapp  # 200
curl -s -o /dev/null -w "mcp   %{http_code}\n" -X POST http://127.0.0.1:8765/mcp        # 401 (no token) = MCP is up
```

On first start, `whisper` and `piper` download the model and the voice: the first voice requests may have to wait.

## 5. Import your passwords (optional)

Once the vault is running:

```bash
cp ~/export-proton-pass.csv ~/backup.2fas import/            # Proton Pass (unencrypted CSV/JSON) and 2FAS
docker compose --profile setup run --rm setup --only proton --only 2fas
shred -u import/*                                            # these exports contain your secrets IN CLEAR TEXT
```
`--dry-run` parses without writing anything. The import can be replayed (duplicates are ignored).

## 6. Internet access: Tailscale Funnel

KaiOS 2.5 has no VPN client: it needs a **public HTTPS address**.

Tailscale prerequisites (web console, once): MagicDNS + HTTPS Certificates enabled, and the `funnel` attribute allowed for your machine in the access policy (*Access controls*) if Funnel is refused.

```bash
sudo tailscale funnel --bg --https=443  http://127.0.0.1:8080    # apps  -> https://<machine>.<tailnet>.ts.net
sudo tailscale funnel --bg --https=8443 http://127.0.0.1:8081    # vault -> https://<machine>.<tailnet>.ts.net:8443 (optional)
tailscale funnel status
```

- Tailscale installed as an **Umbrel app** (container): prefix with `docker exec -it <tailscale-container>` and replace `127.0.0.1` with the Umbrel's LAN IP.
- Funnel only accepts the public ports **443, 8443 and 10000**. Each command publishes one port.
- If you changed `BACKEND_PORT`, adapt the target (`http://127.0.0.1:8090`…).
- The vault can stay off the Internet: just do not run the 2nd command. To remove it: `sudo tailscale funnel --https=8443 off`.
- Test: open `https://<machine>.<tailnet>.ts.net/` in the phone's browser: the "Terminal" page must appear with a valid certificate.

## 7. Install the apps on the phone

1. Phone browser → `https://<machine>.<tailnet>.ts.net/`.
2. Pick an app, **left key = Install** (Beeper, Hermes, VeliBest, IDFM).
3. Vault: `https://<machine>.<tailnet>.ts.net:8443/manifest.webapp`.
4. On first launch, enter the **apps master password**.
5. Accept the microphone, location and camera permissions when the phone asks.

The apps are *hosted*: they load from the server at every launch (no offline mode); a server update therefore applies without reinstalling.

Keys (apps): ↑/↓ navigate · OK confirm · 1-9 shortcuts · ← back · left/right keys = actions · `*` stops sound.
Beeper: in a chat, Up/Down selects a message. Voice message: OK plays it (progress bar, consecutive voice messages auto-play), `6` = 2x speed, `9` = transcribe. Image: OK opens a full-screen viewer (`#` / `*` zoom, arrows pan, `0` fit). Text: OK reads it aloud. `1` write (Up in the input = emoji grid, `1`-`9` insert), `3` refresh, `4` attach (voice, photo, gallery, file, location as raw coordinates). In the room list, search with `0` or the left soft key.

## 8. Operations

```bash
docker compose logs -f <service>              # backend, vault, whisper, piper
docker compose up -d                           # after editing .env
docker compose restart backend
docker compose down                            # stop (the ./data contents stay)
```

**Update**: build a new archive on your PC, copy it, then on the server:
```bash
cd ~ && tar xzf beepad-NEW.tar.gz --exclude='kaios/.env' && cd kaios && docker compose up -d --build
docker builder prune -af && docker image prune -f
```
(`.env` and `data/` are never in the archive, so they are never overwritten.)

**Backups** to make regularly:
- `.env` (tokens, password hashes);
- `data/vault` (encrypted vault, useless without the master password);
- `data/backend/matrix` (the device's E2EE keys: without them, a new device must be set up again + `trust_cli`).
`data/whisper`, `data/piper`, `data/backend/tiles` rebuild themselves.

**The vault locks itself**: its key only lives in RAM and expires after 15 min of inactivity and on restart: you have to log in again, this is normal.

**Changing a password**: apps → `setup --only secrets` (answer "yes" to the replacement). **Vault: do not change the password**, the already-encrypted content would become unreadable.

**MCP token for Hermes**: the wizard prints the configuration block to paste into Hermes at the end of its run. Endpoint `http://<server-ip>:8765/mcp`, header `Authorization: Bearer <MCP_TOKEN>`. To regenerate it: delete the `MCP_TOKEN=` line from `.env`, re-run `setup --only secrets`, then `docker compose up -d`.

**Disk**: ≈ 1 GB once the images are built. The build cache can reach several GB: `docker builder prune -af` after each build.

**GPU (optional)** to speed up whisper: see the `WHISPER_*` variables in `.env.example` and the `docker-compose.nvidia.yml` / `docker-compose.dri.yml` files (`docker compose -f docker-compose.yml -f docker-compose.nvidia.yml up -d --build`).

## 9. Troubleshooting

| Symptom | Lead |
|---|---|
| A port is already in use at startup | change `BACKEND_PORT` / `VAULT_PORT` / `MCP_PORT` in `.env`, then `docker compose up -d` |
| `vault` restarts in a loop | `VAULT_SESSION_SECRET` (≥ 32 chars) or `VAULT_MASTER_PASSWORD_HASH` missing: re-run `setup --only secrets` |
| The password is accepted but the page asks for it again (or "Login impossible: the server requires HTTPS") | access over `http://ip:port` with `COOKIE_SECURE=true`: the browser rejects the cookie. Use HTTPS (Funnel), or for a LAN test set `COOKIE_SECURE=false` in `.env` then `docker compose up -d` |
| "Too many attempts" | 5 failures / 15 min per client: wait or `docker compose restart backend` |
| Beeper: "No rooms (sync in progress…)" | wait 2-3 min; otherwise `docker compose logs backend`, check `MATRIX_*` (`setup --only matrix`) |
| Beeper: "your device is not trusted" | run `docker compose exec backend python -m app.trust_cli` (§4) |
| Beeper: 0 rooms after a restart | wait for the sync to finish (~2 min) |
| Opened image: "download blocked by the network" | a proxy/firewall blocks `cloudflarestorage.com` (host of Beeper media): allow it |
| Voice / "Voice" has no effect | `docker compose logs whisper piper` (model still downloading?); microphone denied on the phone; HTTPS required |
| Location / camera denied | the KaiOS browser requires HTTPS: go through Funnel |
| IDFM departures: "IDFM_PRIM_KEY missing" | `setup --only api`, then `docker compose up -d` |
| `setup`: "Vault unreachable" | start `docker compose up -d --build` first |
| `.env` created as a **directory** by Docker | `rm -r .env && touch .env` **before** running `setup` |
| whisper build: out of memory / very slow | close other apps, or use a smaller `WHISPER_MODEL`; Raspberry Pi: allow 30 min+ |
| Container killed | `docker compose logs <service>`, `docker stats` (memory) |

## 10. Uninstall

```bash
docker compose --profile setup down --rmi local   # stops and removes the project's images
sudo tailscale funnel reset                       # removes the Funnel publications
sudo rm -rf data                                  # DELETES the encrypted vault and the Matrix keys: back up first
```
