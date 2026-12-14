import importlib.util
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured

ENV_NAMES = (
    "DJANGO_DEBUG",
    "DJANGO_SECRET_KEY",
    "DJANGO_ALLOWED_HOSTS",
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    "DJANGO_SECURE_SSL_REDIRECT",
    "DJANGO_HSTS_SECONDS",
    "DJANGO_CACHE",
    "DJANGO_NUM_PROXIES",
    "DATABASE_URL",
    "DATABASE_SSL_REQUIRE",
    "VERCEL_PROJECT_PRODUCTION_URL",
    "VERCEL_URL",
)
SETTINGS_FILE = Path(__file__).resolve().parents[2] / "config" / "settings.py"
URL = "postgres://user:pw@db.example.com:5432/app"


@pytest.fixture
def load(monkeypatch):
    """Run config/settings.py as a fresh module under a clean environment plus the given values."""
    monkeypatch.setattr("dotenv.load_dotenv", lambda *args, **kwargs: False)  # ignore a local .env

    def _load(**env):
        for name in ENV_NAMES:
            monkeypatch.delenv(name, raising=False)
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        spec = importlib.util.spec_from_file_location("settings_under_test", SETTINGS_FILE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    return _load


def production(**extra):
    return {"DJANGO_SECRET_KEY": "x" * 60, "DATABASE_URL": URL, **extra}


def test_secret_key_is_required_when_debug_is_off(load):
    with pytest.raises(ImproperlyConfigured, match="DJANGO_SECRET_KEY"):
        load(DATABASE_URL=URL)
    with pytest.raises(ImproperlyConfigured, match="DJANGO_SECRET_KEY"):
        load(DATABASE_URL=URL, DJANGO_DEBUG="false", DJANGO_SECRET_KEY="  ")


def test_debug_defaults_to_off_and_dev_key_is_only_for_debug(load):
    assert load(**production()).DEBUG is False
    dev = load(DATABASE_URL=URL, DJANGO_DEBUG="true")
    assert dev.DEBUG is True
    assert "insecure" in dev.SECRET_KEY


def test_production_security_settings(load):
    s = load(**production())
    assert s.SECURE_PROXY_SSL_HEADER == ("HTTP_X_FORWARDED_PROTO", "https")
    assert s.SECURE_SSL_REDIRECT is True
    assert s.SESSION_COOKIE_SECURE and s.CSRF_COOKIE_SECURE
    assert s.SECURE_HSTS_SECONDS == 3600
    assert s.STATIC_ROOT.name == "staticfiles"
    assert "whitenoise.middleware.WhiteNoiseMiddleware" in s.MIDDLEWARE
    assert s.MIDDLEWARE.index("whitenoise.middleware.WhiteNoiseMiddleware") == 2


def test_ssl_redirect_can_be_switched_off(load):
    assert load(**production(DJANGO_SECURE_SSL_REDIRECT="false")).SECURE_SSL_REDIRECT is False
    assert load(**production(DJANGO_HSTS_SECONDS="60")).SECURE_HSTS_SECONDS == 60


def test_debug_mode_has_no_https_settings(load):
    s = load(DATABASE_URL=URL, DJANGO_DEBUG="true")
    assert not hasattr(s, "SECURE_SSL_REDIRECT")
    assert not hasattr(s, "SECURE_PROXY_SSL_HEADER")


def test_database_requires_tls_in_production_unless_the_url_says_otherwise(load):
    assert load(**production()).DATABASES["default"]["OPTIONS"]["sslmode"] == "require"
    own = load(**production(DATABASE_URL=URL + "?sslmode=verify-full"))
    assert own.DATABASES["default"]["OPTIONS"]["sslmode"] == "verify-full"
    off = load(**production(DATABASE_SSL_REQUIRE="false"))
    assert "sslmode" not in off.DATABASES["default"].get("OPTIONS", {})
    dev = load(DATABASE_URL=URL, DJANGO_DEBUG="true")
    assert "sslmode" not in dev.DATABASES["default"].get("OPTIONS", {})


def test_database_is_postgres_only_and_required(load):
    with pytest.raises(ImproperlyConfigured, match="DATABASE_URL is required"):
        load(DJANGO_SECRET_KEY="k")
    with pytest.raises(ImproperlyConfigured, match="PostgreSQL"):
        load(DJANGO_SECRET_KEY="k", DATABASE_URL="sqlite:///db.sqlite3")
    s = load(**production())
    assert s.DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql"
    assert s.DATABASES["default"]["CONN_MAX_AGE"] == 60


def test_hosts_and_origins_come_from_the_environment(load):
    s = load(
        **production(
            DJANGO_ALLOWED_HOSTS="api.example.com",
            VERCEL_PROJECT_PRODUCTION_URL="api-app.vercel.app",
            VERCEL_URL="api-app-a1b2c3d4e-team.vercel.app",
            CORS_ALLOWED_ORIGINS="https://app.example.com",
            DJANGO_CSRF_TRUSTED_ORIGINS="https://app.example.com",
        )
    )
    assert s.ALLOWED_HOSTS == [
        "api.example.com",
        "api-app.vercel.app",
        "api-app-a1b2c3d4e-team.vercel.app",
    ]
    assert s.CORS_ALLOWED_ORIGINS == ["https://app.example.com"]
    assert s.CSRF_TRUSTED_ORIGINS == ["https://app.example.com"]


def test_vercel_hosts_are_added_once_and_only_when_set(load):
    assert load(**production()).ALLOWED_HOSTS == ["localhost", "127.0.0.1"]
    s = load(
        **production(
            DJANGO_ALLOWED_HOSTS="api-app.vercel.app",
            VERCEL_PROJECT_PRODUCTION_URL=" api-app.vercel.app ",
            VERCEL_URL="",
        )
    )
    assert s.ALLOWED_HOSTS == ["api-app.vercel.app"]


def test_cache_is_the_database_cache_when_asked(load):
    assert "locmem" in load(**production()).CACHES["default"]["BACKEND"]
    assert "db" in load(**production(DJANGO_CACHE="db")).CACHES["default"]["BACKEND"]


def test_logging_goes_to_stdout_and_http_libraries_stay_quiet(load):
    logging_config = load(**production()).LOGGING
    assert logging_config["handlers"]["console"]["stream"] == "ext://sys.stdout"
    assert logging_config["loggers"]["routing"]["level"] == "INFO"
    assert logging_config["loggers"]["httpx"]["level"] == "WARNING"
    assert logging_config["loggers"]["httpcore"]["level"] == "WARNING"


def test_num_proxies_comes_from_the_environment(load):
    assert load(**production()).REST_FRAMEWORK["NUM_PROXIES"] is None
    assert load(**production(DJANGO_NUM_PROXIES="")).REST_FRAMEWORK["NUM_PROXIES"] is None
    assert load(**production(DJANGO_NUM_PROXIES="1")).REST_FRAMEWORK["NUM_PROXIES"] == 1
    assert load(**production(DJANGO_NUM_PROXIES=" 2 ")).REST_FRAMEWORK["NUM_PROXIES"] == 2
    for bad in ("-1", "one", "1.5"):
        with pytest.raises(ImproperlyConfigured, match="DJANGO_NUM_PROXIES"):
            load(**production(DJANGO_NUM_PROXIES=bad))


NEON_URL = (
    "postgresql://USER:PASS@ep-cool-name-123456.us-east-2.aws.neon.tech/neondb"
    "?sslmode=require&channel_binding=require"
)


def test_a_neon_connection_string_keeps_its_options(load):
    db = load(**production(DATABASE_URL=NEON_URL)).DATABASES["default"]
    assert db["ENGINE"] == "django.db.backends.postgresql"
    assert db["HOST"] == "ep-cool-name-123456.us-east-2.aws.neon.tech"
    assert db["NAME"] == "neondb"
    assert db["OPTIONS"] == {"sslmode": "require", "channel_binding": "require"}
    assert db["CONN_MAX_AGE"] == 60
    assert db["DISABLE_SERVER_SIDE_CURSORS"] is False


def test_the_pooler_host_turns_off_server_side_cursors(load):
    pooled = NEON_URL.replace("ep-cool-name-123456", "ep-cool-name-123456-pooler")
    assert load(**production(DATABASE_URL=pooled)).DATABASES["default"][
        "DISABLE_SERVER_SIDE_CURSORS"
    ]
    # A database or user name that merely contains "-pooler" is not the pooler host.
    tricky = NEON_URL.replace("/neondb", "/my-pooler-db")
    assert not load(**production(DATABASE_URL=tricky)).DATABASES["default"][
        "DISABLE_SERVER_SIDE_CURSORS"
    ]
