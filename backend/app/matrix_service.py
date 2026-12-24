"""Matrix/Beeper client with E2EE (matrix-nio + libolm), keys persisted in DATA_DIR/matrix."""
import asyncio, io, json, logging, os, re, time, unicodedata
from collections import defaultdict, deque

from nio import (AsyncClient, AsyncClientConfig, LoginResponse, MegolmEvent, RoomMessageEmote,
                 RoomMessageImage, RoomMessageNotice, RoomMessageText, RoomMessage,
                 RoomMessagesError, RoomEncryptedAudio, RoomMessageAudio, KeyVerificationStart,
                 KeyVerificationKey, KeyVerificationMac, KeyVerificationCancel, ReceiptEvent, ReceiptType,
                 RoomEncryptedImage, RoomEncryptedMedia)
from nio.crypto import decrypt_attachment

from . import config

log = logging.getLogger("matrix")

NETWORKS = [  # (regex on a bridge's user_id, short tag, name)
    (r"^@(whatsapp|wa)", "WA", "WhatsApp"), (r"^@signal", "SG", "Signal"),
    (r"^@telegram", "TG", "Telegram"), (r"^@(instagram|meta)", "IG", "Instagram"),
    (r"^@(facebook|messenger)", "FB", "Messenger"), (r"^@discord", "DC", "Discord"),
    (r"^@slack", "SL", "Slack"), (r"^@(imessage|imessagego)", "IM", "iMessage"),
    (r"^@(gmessages|sms)", "SM", "SMS"), (r"^@twitter", "TW", "Twitter"),
    (r"^@linkedin", "LI", "LinkedIn"), (r"^@bluesky", "BS", "Bluesky"),
]


def detect_network(room):
    for uid in list(room.users.keys()):
        for rx, tag, name in NETWORKS:
            if re.match(rx, uid):
                return tag, name
    return "MX", "Matrix"


class MatrixService:
    def __init__(self):
        self.dir = os.path.join(config.DATA_DIR, "matrix")
        os.makedirs(os.path.join(self.dir, "store"), exist_ok=True)
        self.creds_file = os.path.join(self.dir, "creds.json")
        self.client = None
        self.task = None
        self.ready = asyncio.Event()
        self.error = None
        self.last = {}                        # room_id -> {"ts","body","sender"}
        self.unread = defaultdict(int)
        self.receipts = defaultdict(dict)     # room_id -> {user_id: ts of last read receipt}, excluding me
        self.media_ev = {}                    # event_id -> image/audio event (to download on demand)
        self.cleared = {}                     # room_id -> ts (ms) when THIS client marked the room as read
        self.recent = defaultdict(lambda: deque(maxlen=60))   # live-received messages, ALREADY decrypted (per room)

    # ---- connection ----
    async def start(self):
        if not config.MATRIX_HOMESERVER:
            self.error = "MATRIX_HOMESERVER not configured"
            return
        self.task = asyncio.create_task(self._run())

    async def _run(self):
        while True:
            try:
                await self._connect()
                await self.client.sync_forever(timeout=30000, full_state=True)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # reconnect with backoff
                self.error = str(e)
                log.exception("matrix loop")
                await asyncio.sleep(15)

    async def _connect(self):
        cfg = AsyncClientConfig(store_sync_tokens=True, encryption_enabled=True)
        creds = {}
        if os.path.exists(self.creds_file):
            creds = json.load(open(self.creds_file))
        elif config.MATRIX_ACCESS_TOKEN:
            creds = {"user_id": config.MATRIX_USER, "device_id": config.MATRIX_DEVICE_ID,
                     "access_token": config.MATRIX_ACCESS_TOKEN}
        user = creds.get("user_id") or config.MATRIX_USER
        self.client = AsyncClient(config.MATRIX_HOMESERVER, user, device_id=creds.get("device_id"),
                                  store_path=os.path.join(self.dir, "store"), config=cfg)
        if creds.get("access_token"):
            self.client.restore_login(user, creds["device_id"], creds["access_token"])
        else:
            r = await self.client.login(config.MATRIX_PASSWORD, device_name=config.MATRIX_DEVICE_ID)
            if not isinstance(r, LoginResponse):
                raise RuntimeError(f"Matrix login failed: {r}")
            json.dump({"user_id": r.user_id, "device_id": r.device_id, "access_token": r.access_token},
                      open(self.creds_file, "w"))
            os.chmod(self.creds_file, 0o600)
        self.client.loaded_sync_token = ""   # full initial sync on every start (otherwise no room is rebuilt)
        if self.client.should_upload_keys:
            await self.client.keys_upload()
        # Optional import of an Element key export (recover encrypted history)
        kf = os.path.join(self.dir, "element-keys.txt")
        if config.MATRIX_KEYS_PASSPHRASE and os.path.exists(kf):
            await self.client.import_keys(kf, config.MATRIX_KEYS_PASSPHRASE)
            os.rename(kf, kf + ".imported")
        self.client.add_event_callback(self._on_message, RoomMessage)
        self.client.add_event_callback(self._on_undecryptable, MegolmEvent)
        self.client.add_ephemeral_callback(self._on_receipt, ReceiptEvent)
        self.client.add_to_device_callback(self._on_verif, (KeyVerificationStart, KeyVerificationKey,
                                                           KeyVerificationMac, KeyVerificationCancel))
        self.error = None
        self.ready.set()

    # ---- callbacks ----
    async def _on_message(self, room, ev):
        ts = getattr(ev, "server_timestamp", 0)
        if ts >= self.last.get(room.room_id, {}).get("ts", 0):
            self.last[room.room_id] = {"ts": ts, "body": self._body(ev), "sender": self._who(room, ev.sender), "me": ev.sender == self.client.user_id}
        self.recent[room.room_id].append({"id": getattr(ev, "event_id", None), "from": "me" if ev.sender == self.client.user_id else self._who(room, ev.sender),
                                          "me": ev.sender == self.client.user_id, "body": self._body(ev), "ts": ts,
                                          "media": self._remember(ev), "dur": self._dur(ev)})
        if ev.sender != self.client.user_id:
            self.unread[room.room_id] = room.unread_notifications

    async def _on_receipt(self, room, ev):
        for r in ev.receipts:
            if r.user_id != self.client.user_id and r.receipt_type == ReceiptType.read:
                cur = self.receipts[room.room_id].get(r.user_id, 0)
                self.receipts[room.room_id][r.user_id] = max(cur, r.timestamp or 0)

    def _read_by_others(self, room_id, ts):
        return any(t >= ts for t in self.receipts.get(room_id, {}).values())

    async def _on_undecryptable(self, room, ev):
        ts = getattr(ev, "server_timestamp", 0)   # an unreadable encrypted message still counts for room sorting
        if ts >= self.last.get(room.room_id, {}).get("ts", 0):
            self.last[room.room_id] = {"ts": ts, "body": "[encrypted message]", "sender": self._who(room, ev.sender), "me": ev.sender == self.client.user_id}
        try:  # request session keys from other devices
            await self.client.request_room_key(ev)
        except Exception:
            pass

    async def _on_verif(self, ev):
        pass  # interactive verification deliberately ignored: we send with ignore_unverified_devices

    # ---- helpers ----
    @staticmethod
    def _body(ev):
        if isinstance(ev, MegolmEvent):
            return "[encrypted message]"
        if isinstance(ev, (RoomMessageImage, RoomEncryptedImage)):
            return "[image]"
        if isinstance(ev, (RoomMessageAudio, RoomEncryptedAudio)):
            return "[voice message]"
        return getattr(ev, "body", "[...]")

    @staticmethod
    def _media(ev):
        """Media type of an event (image/audio) or None."""
        if isinstance(ev, (RoomMessageImage, RoomEncryptedImage)):
            return "image"
        if isinstance(ev, (RoomMessageAudio, RoomEncryptedAudio)):
            return "audio"
        return None

    @staticmethod
    def _dur(ev):
        """Duration (s) of a voice message, if the message gives it."""
        try:
            d = (ev.source.get("content", {}).get("info", {}) or {}).get("duration")
            return round(int(d) / 1000) if d else 0
        except Exception:
            return 0

    def _remember(self, ev):
        k = self._media(ev)
        if k and getattr(ev, "event_id", None):
            self.media_ev[ev.event_id] = ev
            while len(self.media_ev) > 400:
                self.media_ev.pop(next(iter(self.media_ev)))
        return k

    async def fetch_media(self, event_id):
        """Decrypted bytes of an already seen media (image/audio) -> (bytes, mime, kind)."""
        await self._need()
        ev = self.media_ev.get(event_id)
        if not ev:
            raise KeyError("unknown media (reopen the chat)")
        r = await asyncio.wait_for(self.client.download(mxc=ev.url), 60)
        if not hasattr(r, "body"):
            raise RuntimeError("download failed: " + str(r))
        data = r.body
        if data[:15].lower().startswith((b"<!doctype html", b"<html")):
            raise RuntimeError("download blocked by the network (corporate proxy?)")
        if isinstance(ev, RoomEncryptedMedia):
            try:
                data = decrypt_attachment(data, ev.key["k"], ev.hashes["sha256"], ev.iv)
            except Exception as e:
                c = ev.source.get("content", {})
                log.warning("decrypt %s: %s ; dl=%d info.size=%s file.keys=%s sender=%s", event_id, e, len(data),
                            (c.get("info") or {}).get("size"), sorted((c.get("file") or {}).keys()), ev.sender)
                raise
        mime = getattr(ev, "mimetype", None) or "application/octet-stream"
        return data, mime, self._media(ev)

    def _who(self, room, uid):
        return (room.user_name(uid) or uid.split(":")[0].lstrip("@"))[:14]

    # ---- API ----
    @staticmethod
    def _is_bridge_bot(uid):
        loc, _, dom = uid[1:].partition(":")
        return dom.endswith("beeper.local") and loc.endswith("bot")

    def _info(self, room):
        """(name, is_a_chat, contact_names). A Beeper "bridge" room = me + bot + contact: it is ONE chat
        with that person (not a group of 3); with several contacts it is a real group."""
        me = self.client.user_id
        if not any(self._is_bridge_bot(u) for u in room.users):
            others = [u for u in room.users if u != me]
            return (room.display_name or room.room_id), len(others) == 1, []
        contacts = [u for u in room.users if u != me and not self._is_bridge_bot(u)]
        names = [(room.user_name(u) or u[1:].split(":")[0])[:24] for u in contacts]
        if len(contacts) == 1:
            return names[0], True, names
        if room.name:
            return room.name, False, names
        return (", ".join(names[:3]) + (" +%d" % (len(names) - 3) if len(names) > 3 else "")) or (room.display_name or room.room_id), False, names

    def _room_dict(self, rid, room):
        tag, net = detect_network(room)
        name, is_dm, _ = self._info(room)
        last = self.last.get(rid, {})
        ts = last.get("ts", 0)
        unread = room.unread_notifications if ts > self.cleared.get(rid, 0) else 0
        return {"id": rid, "name": name, "dm": is_dm, "net": tag, "network": net,
                "unread": unread, "ts": ts, "last": last.get("body", ""), "last_from": last.get("sender", ""),
                "last_me": bool(last.get("me")), "last_read": bool(last.get("me")) and self._read_by_others(rid, ts)}

    async def rooms(self, limit=60):
        await self._need()
        out = [self._room_dict(rid, room) for rid, room in self.client.rooms.items()]
        out.sort(key=lambda r: r["ts"], reverse=True)
        return out[:limit]

    @staticmethod
    def _norm(t):
        return "".join(c for c in unicodedata.normalize("NFD", (t or "").lower()) if not unicodedata.combining(c))

    def _dm_with(self, uid):
        for rid, room in self.client.rooms.items():
            if room.member_count == 2 and uid in room.users:
                return rid
        return None

    async def search(self, q):
        """Existing rooms (name) + Matrix/Beeper user directory (to write to someone new)."""
        await self._need()
        nq = self._norm(q)
        if len(nq) < 2:
            return {"rooms": [], "users": []}
        dms, groups = [], []
        for rid, room in self.client.rooms.items():
            name, is_dm, members = self._info(room)
            if is_dm:
                if nq in self._norm(name):
                    dms.append(self._room_dict(rid, room))
            elif nq in self._norm(name) or any(nq in self._norm(m) for m in members):   # groups the person is a member of
                groups.append(self._room_dict(rid, room))
        for lst in (dms, groups):
            lst.sort(key=lambda r: r["ts"], reverse=True)
        found = dms[:10] + groups[:10]        # one-to-one chats first, then groups
        users = []
        try:
            from .e2e_trust import Api
            api = Api(config.MATRIX_HOMESERVER, self.client.access_token, self.client.user_id)
            d = await asyncio.wait_for(api.req("POST", "/user_directory/search", {"search_term": q[:60], "limit": 10}), 15)
            for u in d.get("results", []):
                if u["user_id"] != self.client.user_id:
                    users.append({"user_id": u["user_id"], "name": u.get("display_name") or u["user_id"],
                                  "room_id": self._dm_with(u["user_id"])})
        except Exception as e:
            log.info("directory: %s", e)
        have = {r["id"] for r in found}
        users = [u for u in users if u["room_id"] not in have]   # already listed as a room
        return {"rooms": found[:15], "users": users}

    async def start_dm(self, user_id):
        await self._need()
        if not re.match(r"^@[^:\s]+:[^\s]+$", user_id):
            raise ValueError("invalid identifier")
        rid = self._dm_with(user_id)
        if not rid:
            r = await self.client.room_create(is_direct=True, invite=[user_id], initial_state=[
                {"type": "m.room.encryption", "state_key": "", "content": {"algorithm": "m.megolm.v1.aes-sha2"}}])
            if not hasattr(r, "room_id"):
                raise RuntimeError(str(r))
            rid = r.room_id
            for _ in range(40):                     # wait until sync knows the new room
                if rid in self.client.rooms:
                    break
                await asyncio.sleep(0.5)
        room = self.client.rooms.get(rid)
        d = self._room_dict(rid, room) if room else {"id": rid, "name": user_id, "net": "MX", "network": "Matrix"}
        return d

    async def messages(self, room_id, limit=10, before=None, mark_read=True):
        """Page of `limit` messages. `before` = "end" token of the previous page (older). Response: more/end for pagination."""
        await self._need()
        room = self.client.rooms.get(room_id)
        if not room:
            raise KeyError("unknown room")
        first = not before
        try:
            r = await asyncio.wait_for(self.client.room_messages(room_id, start=before or self.client.next_batch or "", limit=limit), 25)
        except Exception as e:                      # timeout or non-standard server response: empty room rather than an error
            log.warning("room_messages %s: %s", room_id, e)
            return {"room": room.display_name, "messages": self._merge(room_id, [], limit) if first else [],
                    "more": False, "end": None, "note": "history unavailable"}
        if isinstance(r, RoomMessagesError) or not hasattr(r, "chunk"):
            return {"room": room.display_name, "messages": self._merge(room_id, [], limit) if first else [],
                    "more": False, "end": None, "note": "history unavailable"}
        msgs = []
        for ev in reversed(r.chunk):
            if isinstance(ev, (RoomMessageText, RoomMessageNotice, RoomMessageEmote, RoomMessageImage,
                               RoomMessageAudio, RoomEncryptedAudio, RoomEncryptedImage, MegolmEvent)):
                msgs.append({"media": self._remember(ev), "dur": self._dur(ev), "id": getattr(ev, "event_id", None),
                             "from": "me" if ev.sender == self.client.user_id else self._who(room, ev.sender),
                             "me": ev.sender == self.client.user_id,
                             "body": self._body(ev), "ts": ev.server_timestamp})
        if first:
            msgs = self._merge(room_id, msgs, limit)
            if mark_read:
                self._mark_read(room_id, r.chunk)
        for m in msgs:
            if m["me"]:
                m["read"] = self._read_by_others(room_id, m["ts"])
        end = getattr(r, "end", None)
        return {"room": self._info(room)[0], "messages": msgs, "end": end, "more": bool(end) and len(r.chunk) >= limit}

    def _mark_read(self, room_id, chunk):
        """Opening a room = reading it: read receipt sent (others see "read", the counter drops to 0)."""
        evs = [e for e in chunk if getattr(e, "event_id", None)]
        if not evs:
            return
        newest = max(evs, key=lambda e: e.server_timestamp)
        self.cleared[room_id] = max(self.cleared.get(room_id, 0), newest.server_timestamp)

        async def go():
            try:
                await self.client.update_receipt_marker(room_id, newest.event_id)
            except Exception as e:
                log.info("read receipt %s: %s", room_id, e)
        asyncio.create_task(go())

    def _merge(self, room_id, hist, limit):
        """History (sometimes encrypted) + live-received already decrypted messages: the latter win."""
        live = {m["id"]: m for m in self.recent.get(room_id, []) if m["id"]}
        out = {m["id"] or id(m): m for m in hist}
        out.update(live)
        return sorted(out.values(), key=lambda m: m["ts"])[-limit:]

    async def shapes(self):
        """Anonymized diagnostic: shapes of member identifiers (digits -> #), no names."""
        await self._need()
        from collections import Counter
        c, sizes = Counter(), Counter()
        for room in self.client.rooms.values():
            sizes[room.member_count] += 1
            for uid in room.users:
                loc, dom = uid[1:].split(":", 1)
                c[re.sub(r"\d+", "#", re.sub(r"[A-Za-z]{4,}(?<![a-z]bot)$", lambda m: m.group(0)[:3] + "~", loc))[:24] + ":" + dom] += 1
        return {"shapes": c.most_common(40), "sizes": sorted(sizes.items())[:8]}

    async def trust(self, recovery_key):
        """Sign this device (cross-signing) + restore history from the key backup."""
        await self._need()
        from .e2e_trust import trust_and_restore
        return await trust_and_restore(self.client, config.MATRIX_HOMESERVER, recovery_key, log)

    async def _prepare_send(self, room_id):
        """Up-to-date member devices + session key shared BEFORE sending (otherwise bridges/other devices cannot read)."""
        room = self.client.rooms.get(room_id)
        if not room or not room.encrypted:
            return
        try:
            if self.client.should_query_keys:
                await self.client.keys_query()
            r = await self.client.share_group_session(room_id, ignore_unverified_devices=True)
            log.info("share_group_session %s: %s members=%d", room_id, type(r).__name__, len(room.users))
        except Exception as e:      # "already shared" is not an error
            log.info("share_group_session %s: %s", room_id, e)

    async def send(self, room_id, text):
        await self._need()
        await self._prepare_send(room_id)
        r = await self.client.room_send(room_id, "m.room.message",
                                        {"msgtype": "m.text", "body": text},
                                        ignore_unverified_devices=True)
        if not hasattr(r, "event_id"):
            log.warning("send %s: %s", room_id, r)
            raise RuntimeError(str(r))
        log.info("send %s ok %s", room_id, r.event_id)
        return {"ok": True, "event_id": r.event_id}

    async def _send_content(self, room_id, content):
        await self._prepare_send(room_id)
        r = await self.client.room_send(room_id, "m.room.message", content, ignore_unverified_devices=True)
        if not hasattr(r, "event_id"):
            raise RuntimeError(str(r))
        return {"ok": True, "event_id": r.event_id}

    async def send_media(self, room_id, kind, data, mime, filename, duration_ms=None, width=None, height=None):
        """kind : "voice" | "image" | "file". Encrypts the attachment if the room is encrypted."""
        await self._need()
        room = self.client.rooms.get(room_id)
        if not room:
            raise KeyError("unknown room")
        encrypt = bool(room.encrypted)
        up, keys = await self.client.upload(lambda *_: io.BytesIO(data), content_type=mime,
                                            filename=filename, encrypt=encrypt, filesize=len(data))
        if not hasattr(up, "content_uri"):
            raise RuntimeError("File upload refused: " + str(up))
        info = {"mimetype": mime, "size": len(data)}
        content = {"body": filename, "info": info}
        if kind == "voice":
            content["msgtype"] = "m.audio"
            info["duration"] = int(duration_ms or 0)
            content["org.matrix.msc3245.voice"] = {}                       # marks a "voice message"
            content["org.matrix.msc1767.audio"] = {"duration": int(duration_ms or 0)}
        elif kind == "image":
            content["msgtype"] = "m.image"
            info.update(w=width, h=height)
        else:
            content["msgtype"] = "m.file"
            content["filename"] = filename
        if encrypt:
            content["file"] = {"url": up.content_uri, **keys}
        else:
            content["url"] = up.content_uri
        return await self._send_content(room_id, content)

    async def send_location(self, room_id, lat, lon, accuracy=None):
        # Beeper bridges reject m.location ("unsupported"): we send a
        # text with the raw coordinates, accepted everywhere.
        await self._need()
        return await self._send_content(room_id, {
            "msgtype": "m.text", "body": f"{lat:.6f}, {lon:.6f}"})

    async def _need(self):
        if self.error and not self.ready.is_set():
            raise RuntimeError("Matrix unavailable: " + self.error)
        await asyncio.wait_for(self.ready.wait(), 20)

    def status(self):
        return {"ready": self.ready.is_set(), "error": self.error,
                "rooms": len(self.client.rooms) if self.client else 0}

    async def stop(self):
        if self.task:
            self.task.cancel()
        if self.client:
            await self.client.close()


matrix = MatrixService()
