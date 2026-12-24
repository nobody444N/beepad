"""Makes the server device "trusted" and restores history, from the Beeper/Element recovery key.

1. recovery key (base58) -> secret storage key (4S)
2. 4S -> cross-signing "self-signing" key -> signature of THIS device, sent to the server
3. 4S -> key backup key (megolm backup) -> import of session keys into the nio store
Nothing is written to disk except the imported session keys (in the usual nio store)."""
import base64, hashlib, hmac, json
import aiohttp
import olm
from cryptography.hazmat.primitives import hashes, padding
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from nio.crypto import InboundGroupSession

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def b64d(s):
    s = s.replace("-", "+").replace("_", "/")
    return base64.b64decode(s + "=" * (-len(s) % 4))


def b64e(b):
    return base64.b64encode(b).decode().rstrip("=")


def decode_recovery_key(text):
    n = 0
    for ch in "".join(text.split()):
        if ch not in B58:
            raise ValueError("invalid recovery key (unexpected character)")
        n = n * 58 + B58.index(ch)
    raw = n.to_bytes(35, "big")
    parity = 0
    for b in raw[:-1]:
        parity ^= b
    if raw[0] != 0x8B or raw[1] != 0x01 or parity != raw[-1]:
        raise ValueError("invalid recovery key (checksum)")
    return raw[2:34]


def _derive(key, name):
    okm = HKDF(algorithm=hashes.SHA256(), length=64, salt=b"\0" * 8, info=name.encode()).derive(key)
    return okm[:32], okm[32:]


def _ctr(aes_key, iv, data):
    c = Cipher(algorithms.AES(aes_key), modes.CTR(iv)).encryptor()
    return c.update(data) + c.finalize()


def decrypt_secret(key, name, blob):
    aes_key, mac_key = _derive(key, name)
    ct = b64d(blob["ciphertext"])
    if not hmac.compare_digest(hmac.new(mac_key, ct, hashlib.sha256).digest(), b64d(blob["mac"])):
        raise ValueError("incorrect recovery key (MAC)")
    return _ctr(aes_key, b64d(blob["iv"]), ct)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def decrypt_backup_session(priv, data):
    shared = priv.exchange(X25519PublicKey.from_public_bytes(b64d(data["ephemeral"])))
    okm = HKDF(algorithm=hashes.SHA256(), length=80, salt=b"\0" * 32, info=b"").derive(shared)
    aes_key, mac_key, iv = okm[:32], okm[32:64], okm[64:]
    ct = b64d(data["ciphertext"])
    # libolm computes this MAC over an EMPTY message (implementation quirk), truncated to 8 bytes
    if not hmac.compare_digest(hmac.new(mac_key, b"", hashlib.sha256).digest()[:8], b64d(data["mac"])):
        raise ValueError("mac")
    dec = Cipher(algorithms.AES(aes_key), modes.CBC(iv)).decryptor()
    pt = dec.update(ct) + dec.finalize()
    un = padding.PKCS7(128).unpadder()
    return json.loads(un.update(pt) + un.finalize())


class Api:
    def __init__(self, homeserver, token, user):
        self.base, self.user = homeserver.rstrip("/") + "/_matrix/client/v3", user
        self.h = {"Authorization": "Bearer " + token}

    async def req(self, method, path, body=None, ok404=False):
        async with aiohttp.ClientSession(headers=self.h, timeout=aiohttp.ClientTimeout(total=300)) as s:
            async with s.request(method, self.base + path, json=body) as r:
                if r.status == 404 and ok404:
                    return None
                if r.status >= 400:
                    raise RuntimeError("%s %s -> %s %s" % (method, path.split("?")[0], r.status, (await r.text())[:150]))
                return await r.json()

    def account_data(self, typ):
        return self.req("GET", "/user/%s/account_data/%s" % (self.user, typ), ok404=True)


async def trust_and_restore(client, homeserver, recovery_key, log):
    """client: connected nio AsyncClient. Returns a results dict."""
    out = {"signed": False, "backup_found": False, "imported": 0, "failed": 0, "notes": []}
    key = decode_recovery_key(recovery_key)
    api = Api(homeserver, client.access_token, client.user_id)

    # ---- check the secret storage key ----
    dk = await api.account_data("m.secret_storage.default_key")
    if not dk:
        raise RuntimeError("No secret storage (4S) on this account")
    kid = dk["key"]
    info = await api.account_data("m.secret_storage.key." + kid)
    if info and info.get("mac") and info.get("iv"):
        aes_key, mac_key = _derive(key, "")
        ct = _ctr(aes_key, b64d(info["iv"]), b"\0" * 32)
        if not hmac.compare_digest(hmac.new(mac_key, ct, hashlib.sha256).digest(), b64d(info["mac"])):
            raise ValueError("This recovery key does not match this account")

    async def secret(name):
        d = await api.account_data(name)
        blob = ((d or {}).get("encrypted") or {}).get(kid)
        if not blob:
            return None
        return b64d(decrypt_secret(key, name, blob).decode())

    # ---- device signature ----
    seed = await secret("m.cross_signing.self_signing")
    if seed:
        signer = olm.PkSigning(seed)
        q = await api.req("POST", "/keys/query", {"device_keys": {client.user_id: []}})
        ssk = ((q.get("self_signing_keys") or {}).get(client.user_id) or {}).get("keys") or {}
        if signer.public_key not in ssk.values():
            raise RuntimeError("the recovered signing key does not match the account's")
        dev = (q["device_keys"].get(client.user_id) or {}).get(client.device_id)
        if not dev:
            raise RuntimeError("server device not found on the Beeper side")
        body = {k: v for k, v in dev.items() if k not in ("signatures", "unsigned")}
        sig = signer.sign(canonical(body))
        dev.pop("unsigned", None)
        dev.setdefault("signatures", {}).setdefault(client.user_id, {})["ed25519:" + signer.public_key] = sig
        r = await api.req("POST", "/keys/signatures/upload", {client.user_id: {client.device_id: dev}})
        out["signed"] = not (r or {}).get("failures")
        if not out["signed"]:
            out["notes"].append("signing failed: %s" % json.dumps(r.get("failures"))[:200])
    else:
        out["notes"].append("no cross-signing key in secret storage")

    # ---- key backup ----
    bk = await secret("m.megolm_backup.v1")
    ver = await api.req("GET", "/room_keys/version", ok404=True)
    if bk and ver:
        out["backup_found"] = True
        priv = X25519PrivateKey.from_private_bytes(bk)
        data = await api.req("GET", "/room_keys/keys?version=" + ver["version"])
        store, mach = client.olm.inbound_group_store, client.olm
        for rid, rd in (data.get("rooms") or {}).items():
            for sid, sd in (rd.get("sessions") or {}).items():
                try:
                    k = decrypt_backup_session(priv, sd["session_data"])
                    sess = InboundGroupSession.import_session(
                        k["session_key"], (k.get("sender_claimed_keys") or {}).get("ed25519", ""),
                        k["sender_key"], rid, k.get("forwarding_curve25519_key_chain") or [])
                    if store.add(sess):
                        mach.save_inbound_group_session(sess)
                    out["imported"] += 1
                except Exception:
                    out["failed"] += 1
    else:
        out["notes"].append("no key backup found" if not ver else "backup key missing from secret storage")
    log.info("trust: %s", {k: v for k, v in out.items()})
    return out
