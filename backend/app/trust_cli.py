"""Usage: docker compose exec backend python -m app.trust_cli
Asks for the recovery key (hidden input), sends it to the local backend, stores it nowhere."""
import getpass, json, os, urllib.request, urllib.error

key = getpass.getpass("Beeper recovery key (hidden input): ").strip()
req = urllib.request.Request("http://127.0.0.1:8080/internal/matrix/trust", data=json.dumps({"key": key}).encode(),
                             headers={"Content-Type": "application/json", "X-Internal-Token": os.environ.get("INTERNAL_TOKEN", "")})
try:
    r = json.load(urllib.request.urlopen(req, timeout=600))
    print("Device signed (trusted):", "YES" if r["signed"] else "no")
    print("Key backup found           :", "yes" if r["backup_found"] else "no")
    print("Session keys imported     :", r["imported"], "(failed:", r["failed"], ")")
    for n in r["notes"]:
        print("Note:", n)
except urllib.error.HTTPError as e:
    print("Error", e.code, e.read().decode()[:300])
