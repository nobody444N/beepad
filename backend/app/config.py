import os


def env(name, default=""):
    return os.environ.get(name, default)


DATA_DIR = env("DATA_DIR", "/data")
WEB_DIR = env("WEB_DIR", "/srv/web")

MASTER_PASSWORD_HASH = env("MASTER_PASSWORD_HASH")
SESSION_SECRET = env("SESSION_SECRET")
COOKIE_SECURE = env("COOKIE_SECURE", "true").lower() == "true"
SESSION_DAYS = int(env("SESSION_DAYS", "90"))
COOKIE_NAME = "kaios_session"

MCP_TOKEN = env("MCP_TOKEN")
INTERNAL_TOKEN = env("INTERNAL_TOKEN")

HERMES_BASE_URL = env("HERMES_BASE_URL").rstrip("/")
HERMES_API_KEY = env("HERMES_API_KEY")
HERMES_MODEL = env("HERMES_MODEL", "hermes-agent")

MATRIX_HOMESERVER = env("MATRIX_HOMESERVER")
MATRIX_USER = env("MATRIX_USER")
MATRIX_PASSWORD = env("MATRIX_PASSWORD")
MATRIX_ACCESS_TOKEN = env("MATRIX_ACCESS_TOKEN")
MATRIX_DEVICE_ID = env("MATRIX_DEVICE_ID", "BEEPAD")
MATRIX_KEYS_PASSPHRASE = env("MATRIX_KEYS_PASSPHRASE")

WHISPER_URL = env("WHISPER_URL", "http://whisper:9000")
PIPER_URL = env("PIPER_URL", "http://piper:5000")

VELIBEST_API = env("VELIBEST_API", "https://tdqr.ovh/api").rstrip("/")
HOME_LAT = float(env("HOME_LAT", "48.8566"))
HOME_LON = float(env("HOME_LON", "2.3522"))
IDFM_PRIM_KEY = env("IDFM_PRIM_KEY")
