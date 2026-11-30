"""Central configuration. Everything sensitive comes from environment variables (.env)."""
import os
import secrets
from datetime import timedelta

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")


def env_bool(name, default=False):
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def load_secret_key():
    """Use SECRET_KEY from the environment; otherwise create one once and keep it in instance/.

    This keeps local development working without silently using a guessable default key.
    For real deployments set SECRET_KEY explicitly.
    """
    key = os.getenv("SECRET_KEY")
    if key and not key.startswith("replace-with"):
        return key
    os.makedirs(INSTANCE_DIR, exist_ok=True)
    path = os.path.join(INSTANCE_DIR, ".secret_key")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            return fh.read().strip()
    key = secrets.token_hex(32)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(key)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return key


# ---- Business rules (single source of truth for backend, chatbot text and UI) ----
AREAS = ["Whitefield", "Marathahalli", "Electronic City", "Indiranagar",
         "Koramangala", "Jayanagar", "HSR Layout", "Rajajinagar"]
SLOT_HOURS = [9, 11, 13, 15, 17, 19]      # request windows offered in the UI
SERVICE_OPEN_HOUR, SERVICE_CLOSE_HOUR = 8, 20
MIN_NOTICE_HOURS = 3
MAX_ADVANCE_DAYS = 30
MAX_OPEN_BOOKINGS = 5                     # Pending + Confirmed per customer
OTP_TTL_MINUTES = 5
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_SECONDS = 60
MAX_SAVED_ADDRESSES = 10


def database_uri():
    """DATABASE_URL if it is a real database URL; otherwise the local SQLite file.

    A mistaken value such as a web address (http://...) is ignored instead of crashing the app.
    """
    url = (os.getenv("DATABASE_URL") or "").strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.split(":", 1)[0].split("+", 1)[0] in ("sqlite", "postgresql", "mysql", "mariadb"):
        return url
    return "sqlite:///" + os.path.join(INSTANCE_DIR, "free2work.db")


def google_credentials():
    """Return (id, secret) only when both look usable; the secret must differ from the client id."""
    cid = (os.getenv("GOOGLE_CLIENT_ID") or "").strip()
    secret = (os.getenv("GOOGLE_CLIENT_SECRET") or "").strip()
    if not cid or not secret or secret == cid:
        return None, None
    return cid, secret


_GID, _GSECRET = google_credentials()


class Config:
    DEBUG = env_bool("FLASK_DEBUG")
    SECRET_KEY = None  # filled in by create_app()
    SQLALCHEMY_DATABASE_URI = database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = env_bool("COOKIE_SECURE")
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)

    WTF_CSRF_TIME_LIMIT = None          # token lives as long as the session; the UI also refreshes it
    MAX_CONTENT_LENGTH = 256 * 1024     # JSON API only - no uploads

    RATELIMIT_STORAGE_URI = os.getenv("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_HEADERS_ENABLED = True

    TRUST_PROXY = os.getenv("TRUST_PROXY") == "1"
    GOOGLE_CLIENT_ID = _GID
    GOOGLE_CLIENT_SECRET = _GSECRET
    GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI")  # optional override for deployments

    # Development helper: print the OTP in the server console instead of emailing it.
    # Only honoured when FLASK_DEBUG=true, so it can never fake a login in production.
    DEV_PRINT_OTP = env_bool("DEV_PRINT_OTP")


class TestingConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SECRET_KEY = "test-secret-key"
    WTF_CSRF_ENABLED = False
    RATELIMIT_ENABLED = False
    GOOGLE_CLIENT_ID = None
    GOOGLE_CLIENT_SECRET = None
