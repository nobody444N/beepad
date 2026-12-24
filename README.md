<div align="center">

<img src="docs/img/banner.png" alt="Beepad" width="820">

# Beepad

### An unofficial, self-hosted Beeper client for KaiOS feature phones

Read and answer every chat from one list on a **KaiOS 2.5 keypad phone** — voice messages, photos, dictation.
Your own server runs the client; **[Beeper](https://www.beeper.com) runs the bridges**, so a Beeper account is required.
Four small extra apps come along for the ride.

[**Documentation**](https://nobody444N.github.io/beepad/) · [Deployment guide](DEPLOY.md) · [What it needs](#what-it-needs)

<img src="docs/img/phone-beeper-rooms.png" alt="All chats in one list" width="200">
<img src="docs/img/phone-beeper-chat.png" alt="A conversation" width="200">
<img src="docs/img/phone-beeper-voice.png" alt="Voice messages" width="200">
<img src="docs/img/phone-beeper-emoji.png" alt="Emoji grid" width="200">

</div>

---

## The point

A feature phone is a good phone and a terrible messenger. This project fixes the second half without touching the first: your
conversations arrive through your [Beeper](https://www.beeper.com) account — which bridges WhatsApp, Instagram, Messenger, Signal,
Telegram, Discord, Google Messages and more into one encrypted inbox — and this is the client that puts that inbox on the keypad.

**What runs where**, since "self-hosted" is easy to oversell here:

| Layer | Who runs it | What it does |
|---|---|---|
| The networks | WhatsApp, Instagram, Signal… | Where your contacts are |
| The bridges | **Beeper** | Connects those networks to a Matrix account and relays your messages; attachments live on their object storage. Not self-hosted, and this project does not change that |
| The client | **You** | Your server logs in as a Matrix device, holds its encryption keys, decrypts, caches, transcribes, speaks, and serves the apps |
| The phone | You | Displays and captures only — keypad, microphone, camera, GPS |

So the vault, the speech models, the maps and the AI connection stay on your machine, and your messages are decrypted there rather
than inside a third-party app — but they still travel through Beeper's infrastructure, under their terms.

| In a conversation | How |
|---|---|
| **Voice messages** | Play with a progress bar, auto-chain the consecutive ones, double speed, or transcribe to text (Whisper, on your machine) |
| **Photos** | Thumbnail in the bubble, full-screen viewer with zoom to ×8 and panning, no colour filter |
| **Dictation** | Speak instead of typing; the text lands in the field. Any message can also be read aloud (Piper) |
| **Attachments** | Voice message, camera photo, gallery file, or your position as plain coordinates every bridge accepts |
| **Emoji** | A 3×3 grid on keys 1–9, with pages and a recent row |
| **Encryption** | End-to-end over Matrix. Your server is its own verified device and keeps the keys, so decryption happens at home |

Keys: `↑↓` select a message · `OK` play, open or read aloud · `6` double speed · `9` transcribe · `1` write · `3` refresh · `4` attach · `0` search · `←` back.

## Also included

Four smaller apps ship in the same bundle. Install the ones you want.

| App | What it does |
|---|---|
| **Hermes** | Type or speak to your own AI agent (any OpenAI-compatible API), answer read aloud. An MCP server lets it read your chats and look things up — never the vault |
| **Vault** | Passwords and TOTP codes, AES-256-GCM at rest, in a separate service with its own network, volume and password. Imports Proton Pass and 2FAS |
| **VeliBest** | Shared bikes: nearby stations ranked by availability, per-bike detail, map |
| **IDFM** | Paris-region transit: live departures, routes, stop map. The one regional app of the set |

<div align="center">
<img src="docs/img/phone-hermes-chat.png" alt="AI assistant" width="168">
<img src="docs/img/phone-vault-totp.png" alt="2FA codes" width="168">
<img src="docs/img/phone-velibest-nearby.png" alt="Bike stations" width="168">
<img src="docs/img/phone-idfm-menu.png" alt="Transit app" width="168">
</div>

## What it needs

- A **Beeper account** and its recovery code (Settings → Security). Beeper does the bridging; this project is the client.
- A **KaiOS 2.5 phone** with a keypad — Nokia 6300 4G, 8000 4G, 2720 Flip and similar.
- An **always-on server** with Docker: x86_64 or aarch64, 2 GB free RAM for the build, ~1 GB of disk afterwards. Umbrel, a mini-PC or a Raspberry Pi all work.
- **Tailscale** on that server: KaiOS has no VPN client, so the phone needs a public HTTPS address, which Funnel provides with a valid certificate.

## Install

```bash
git clone https://github.com/nobody444N/beepad.git ~/beepad && cd ~/beepad
touch .env && mkdir -p data/backend data/vault data/whisper data/piper import
sudo chown -R 1000:1000 data

docker compose --profile setup run --rm setup --only secrets --only api --only matrix --only tailscale
docker compose up -d --build
docker compose exec backend python -m app.trust_cli      # paste your recovery code, once
```

Then publish it, and install the apps from the phone's browser:

```bash
sudo tailscale funnel --bg --https=443 http://127.0.0.1:8080
```

Full tutorials, with screenshots and troubleshooting:

| Guide | What it covers |
| --- | --- |
| [Install the server](https://nobody444N.github.io/beepad/install.html) | Prerequisites, the wizard, build, device trust, Tailscale Funnel |
| [Put it on the phone](https://nobody444N.github.io/beepad/phone.html) | Browser, one-tap install, WebIDE over USB, debug mode — and why no jailbreak is needed |
| [Messaging](https://nobody444N.github.io/beepad/beeper.html) | Screens, every key, voice, photos, encryption |
| [The four extras](https://nobody444N.github.io/beepad/apps.html) | Hermes, Vault, VeliBest, IDFM — and how to configure each |
| [Settings & operations](https://nobody444N.github.io/beepad/reference.html) | Every `.env` key, backups, updates, troubleshooting |

Or, in this repository: [DEPLOY.md](DEPLOY.md).

> Publishing that site from this repository: *Settings → Pages → Deploy from a branch → `main` / `/docs`*.

## Architecture

```
 KaiOS 2.5 phone (hosted web apps)
        │  HTTPS (Tailscale Funnel)
        ▼
 ┌──────────────────────── Docker host ─────────────────────────────────────────┐
 │  backend (FastAPI, :8080)  ──► whisper (STT)   piper (TTS)    [core network] │
 │   ├ web apps + API + maps + Matrix E2EE (matrix-nio)                          │
 │   ├ VeliBest · IDFM (open data + PRIM) · Hermes (OpenAI-compatible API)       │
 │   └ MCP (:8765, never published) ◄── your agent                              │
 │                                                                               │
 │  vault (FastAPI, :8081)   [vaultnet network, separate volume]  ← NO link with │
 │                                                                the backend/MCP│
 └───────────────────────────────────────────────────────────────────────────────┘
```

```
backend/        FastAPI: auth, Matrix, speech, agent, bikes, transit, tiles, MCP, diagnostics
vault/          Vault service + its KaiOS app
web/            KaiOS apps: launcher, shared/ui.{js,css} mini-framework, one folder per app
whisper/        whisper.cpp server (CPU by default, CUDA/Vulkan optional)
piper/          Piper binary + small HTTP server
setup/          One-shot wizard: secrets, APIs, Beeper login, Proton/2FAS imports
tools/          dev_server.py, gen_icons.py, gen_banner.py, kaiosrt_run.py, smoke_test.py
```

**Front-end.** Pure ES5 HTML/CSS/JS for Gecko 48, no framework, ~25 KB shared (8 KB compressed): screens, lists, prompts, toasts,
soft keys, voice recording and playback, speech synthesis, tile map, camera and file pickers, geolocation, login.

**Art direction.** Olive LCD screen (`#C7CEB2` / `#E3E8D0`, ink `#1A2410`), monospace type, inverse-video focus, numeric shortcuts on the last line.

## Security

- **Login**: master password (scrypt), signed `HttpOnly; Secure; SameSite` cookie, five failures per fifteen minutes per real client
  (read from `X-Forwarded-For` behind the tunnel). The `/internal/*` routes reject anything coming through a proxy.
- **The vault wall**: own container, own network, own volume, own password, and only its own environment variables — the backend
  never sees the vault hash or secret. No MCP tool and no web route touches it. The key is derived with scrypt and kept in RAM only
  (it expires after fifteen minutes and on restart). TOTP secrets never leave the server; only the code does. The vault uses no cookie:
  its token lives in the `localStorage` of its own origin, so the backend cannot receive it even on a shared hostname.
- **MCP**: bearer token, port 8765 unpublished by default, a fixed tool list, allow-listed diagnostics.
- **Exposure**: only what you publish through Funnel is reachable; the vault can stay off the Internet entirely.

## Data and external services

- **Messaging**: `matrix-nio` with end-to-end encryption; attachments are encrypted when the room is.
- **Maps**: OpenStreetMap tiles downloaded by the server, simplified, recoloured in LCD green, cached (100 MB cap) and served only
  to the connected phone. Light personal use; set `TILE_URL` to your own provider for anything heavier.
- **VeliBest** (`tdqr.ovh`): the API only tracks part of the bikes a station reports, and the app says so ("N tracked / total").
- **IDFM**: `arrets-lignes` open data for search, PRIM Navitia for real time (free `IDFM_PRIM_KEY`).
- **Hermes**: any OpenAI-compatible `chat/completions` endpoint.

## Development

```bash
python3 tools/dev_server.py     # local server on :8080, password "test", Matrix off, real bike/transit APIs
python3 tools/smoke_test.py     # end-to-end checks against a running stack
python3 tools/gen_icons.py      # regenerate the app icons (Pillow)
python3 tools/gen_banner.py     # regenerate the banner and logo
```

For the apps themselves: the official KaiOS simulator (Kaiosrt / WebIDE); `tools/kaiosrt_run.py <manifest-url>` installs one by script.
The vault runs standalone under uvicorn (`SHARED_DIR`, `WEB_DIR`, `DATA_DIR`, `VAULT_MASTER_PASSWORD_HASH`, `VAULT_SESSION_SECRET`).

## Status

**Verified**: Docker builds and startup, the vault API (auth, encryption, TOTP, rate limiting), real messaging over Beeper (sync,
encrypted send and receive, trusted device via recovery code, search, pagination, read receipts, attachments, image decryption),
live departures and routes, bikes, Proton/2FAS import, the apps in the KaiOS simulator, and the ES5 syntax of the front-end.

**Not verified**: a real handset (microphone, GPS, camera, performance), Tailscale Funnel and its certificate in the KaiOS browser,
playback of real received voice messages, the read indicator (it depends on what each bridge sends back), and starting a new chat from search.

**Known limits**: no notifications — nothing runs while an app is closed; received videos and shared locations are shown as text;
hosted apps mean no offline mode.

## Scope and naming

The messaging, assistant and vault apps are generic. **VeliBest** and **IDFM** are specific to the Paris region (French open data and
a third-party API). The interface is in English; the speech model and the voice are configurable, French included, in `.env.example`.

Not affiliated with Beeper, WhatsApp, Instagram, Signal, Telegram or KaiOS Technologies.
