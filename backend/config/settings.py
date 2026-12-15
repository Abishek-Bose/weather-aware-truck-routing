"""Django settings, configured through environment variables."""

import os
from pathlib import Path
from urllib.parse import urlparse

import dj_database_url
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

_env_file = BASE_DIR / ".env"
if _env_file.exists():
    load_dotenv(_env_file)


def _env_list(name: str, default: str) -> list[str]:
    raw = os.environ.get(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _env_int_or_none(name: str) -> int | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    if not raw.isdigit():
        raise ImproperlyConfigured(f"{name} must be a whole number >= 0, got {raw!r}")
    return int(raw)


DEBUG = _env_bool("DJANGO_DEBUG", False)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "").strip()
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "insecure-dev-only-key-do-not-use-in-production"
    else:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is not true.")

ALLOWED_HOSTS = _env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
# Set by Vercel, as host names without a scheme: the production domain and this deployment's own.
for _name in ("VERCEL_PROJECT_PRODUCTION_URL", "VERCEL_URL"):
    _host = os.environ.get(_name, "").strip()
    if _host and _host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_host)
CORS_ALLOWED_ORIGINS = _env_list("CORS_ALLOWED_ORIGINS", "http://localhost:5173")
CSRF_TRUSTED_ORIGINS = _env_list("DJANGO_CSRF_TRUSTED_ORIGINS", "")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.staticfiles",
    "rest_framework",
    "corsheaders",
    "routing",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
# WSGI only: with an ASGI entry point Vercel would run Django under ASGI, where each request opens
# its own database connection.
WSGI_APPLICATION = "config.wsgi.application"

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
if not DATABASE_URL:
    raise ImproperlyConfigured("DATABASE_URL is required (PostgreSQL)")
if urlparse(DATABASE_URL).scheme not in {"postgres", "postgresql"}:
    raise ImproperlyConfigured("DATABASE_URL must be a PostgreSQL URL (postgres://...)")
# Hosted databases need TLS. A URL that sets its own sslmode wins; DATABASE_SSL_REQUIRE=false
# turns the default off (for a database on a private network).
_ssl_require = (
    not DEBUG and _env_bool("DATABASE_SSL_REQUIRE", True) and "sslmode=" not in DATABASE_URL
)
DATABASES = {
    "default": dj_database_url.parse(DATABASE_URL, conn_max_age=60, ssl_require=_ssl_require)
}
# A "-pooler" host (for example Neon's) is PgBouncer in transaction mode, which cannot keep the
# server-side cursors Django uses for iterator().
if "-pooler" in (urlparse(DATABASE_URL).hostname or ""):
    DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = True

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
    "EXCEPTION_HANDLER": "routing.api.errors.exception_handler",
    # Proxies in front of the app. The client address for throttling is then the Nth entry from
    # the right of X-Forwarded-For, which the client cannot forge. None (dev) trusts the header.
    "NUM_PROXIES": _env_int_or_none("DJANGO_NUM_PROXIES"),
    "DEFAULT_THROTTLE_RATES": {"plan": "30/min", "geocode": "60/min", "heatmap": "30/min"},
}

# One long plan needs about 350 weather cells and its heatmap about 250 more; the default of 300
# entries would evict them before the next request.
CACHE_MAX_ENTRIES = 20_000

# The cache holds weather, routes, place searches, heatmaps and the rate-limit counts.
# "locmem" (default) is per process: each server instance keeps its own copy, and a request on a
# fresh instance fetches again. "db" is shared between instances; create its table once with
# `manage.py createcachetable`. Every cache call is then a database query. "redis" is shared
# between instances and needs REDIS_URL; it has no entry limit, every key expires on its own.
REDIS_CONNECT_TIMEOUT_S = 1.0
REDIS_TIMEOUT_S = 2.0  # per command
REDIS_HEALTH_CHECK_S = 30  # ping a connection idle longer than this before using it
# A shared cache outlives a deploy, and its values are pickled Python objects. Each Vercel
# deployment reads and writes its own keys, so new code never unpickles what older code wrote.
_deployment = os.environ.get("VERCEL_DEPLOYMENT_ID", "").strip() or "local"
CACHE_KEY_PREFIX = f"weather-routing:{_deployment}"

_cache = os.environ.get("DJANGO_CACHE", "").strip().lower() or "locmem"
if _cache == "redis":
    from redis.backoff import NoBackoff
    from redis.connection import parse_url
    from redis.exceptions import ConnectionError as RedisConnectionError
    from redis.retry import Retry

    REDIS_URL = os.environ.get("REDIS_URL", "").strip()
    if not REDIS_URL:
        raise ImproperlyConfigured("DJANGO_CACHE=redis needs REDIS_URL (redis:// or rediss://)")
    _redis_parts = urlparse(REDIS_URL)
    _redis_scheme = _redis_parts.scheme
    if _redis_scheme not in {"redis", "rediss"}:
        raise ImproperlyConfigured("REDIS_URL must start with redis:// or rediss://")
    # Checked here because the client reads the URL only on first use, where a bad one would fail
    # every request. The message leaves out the URL: it carries the password.
    try:
        _redis_host = parse_url(REDIS_URL).get("host")
    except ValueError:
        _redis_host = None
    # An "@" after the host means a / # or ? in the password cut the URL short.
    _after_host = _redis_parts.path + _redis_parts.query + _redis_parts.fragment
    if not _redis_host or "@" in _after_host:
        raise ImproperlyConfigured(
            "REDIS_URL is not a valid URL (percent-encode / # ? @ in the password)"
        ) from None
    if _redis_scheme == "redis" and not DEBUG:
        # The URL carries the password; outside development it must travel over TLS.
        raise ImproperlyConfigured("REDIS_URL must use rediss:// (TLS) when DJANGO_DEBUG is off")
    CACHES = {
        "default": {
            "BACKEND": "routing.cache.SafeRedisCache",
            "LOCATION": REDIS_URL,
            "KEY_PREFIX": CACHE_KEY_PREFIX,
            "OPTIONS": {
                "socket_connect_timeout": REDIS_CONNECT_TIMEOUT_S,
                "socket_timeout": REDIS_TIMEOUT_S,
                "health_check_interval": REDIS_HEALTH_CHECK_S,
                # One more try when the server dropped the connection. Not on a timeout: each
                # retry would wait the full timeout again.
                "retry": Retry(NoBackoff(), 1, supported_errors=(RedisConnectionError,)),
            },
        }
    }
elif _cache == "db":
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.db.DatabaseCache",
            "LOCATION": "django_cache",
            "KEY_PREFIX": CACHE_KEY_PREFIX,
            "OPTIONS": {"MAX_ENTRIES": CACHE_MAX_ENTRIES},
        }
    }
elif _cache == "locmem":
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "OPTIONS": {"MAX_ENTRIES": CACHE_MAX_ENTRIES},
        }
    }
else:
    raise ImproperlyConfigured(f"DJANGO_CACHE must be locmem, db or redis, got {_cache!r}")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "stream": "ext://sys.stdout",
            "formatter": "plain",
        }
    },
    "loggers": {
        "routing": {"handlers": ["console"], "level": "INFO"},
        # These log every request URL at INFO, and a routing URL carries the API key.
        "httpx": {"level": "WARNING"},
        "httpcore": {"level": "WARNING"},
    },
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

if not DEBUG:
    # Behind the host's TLS proxy (Vercel): trust its forwarded protocol and require HTTPS.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = _env_bool("DJANGO_SECURE_SSL_REDIRECT", True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # HSTS is sticky in browsers, so the default is one hour. Set DJANGO_HSTS_SECONDS higher
    # (or 0 to turn it off) once the HTTPS setup is settled.
    SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", "3600") or 0)
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
