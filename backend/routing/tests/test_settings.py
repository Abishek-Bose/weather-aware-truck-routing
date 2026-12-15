import pytest
import redis
from django.core.exceptions import ImproperlyConfigured

URL = "postgres://user:pw@db.example.com:5432/app"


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
    assert "locmem" in load(**production(DJANGO_CACHE=" LocMem ")).CACHES["default"]["BACKEND"]
    assert "db" in load(**production(DJANGO_CACHE="db")).CACHES["default"]["BACKEND"]


REDIS_TLS_URL = "rediss://default:secret@cache-1.upstash.io:6379"


def test_redis_cache_uses_the_url_with_short_timeouts(load):
    settings = load(**production(DJANGO_CACHE="redis", REDIS_URL=f" {REDIS_TLS_URL} "))
    cache = settings.CACHES["default"]
    assert cache["BACKEND"] == "routing.cache.SafeRedisCache"
    assert cache["LOCATION"] == REDIS_TLS_URL
    assert cache["KEY_PREFIX"] == "weather-routing:local"
    options = cache["OPTIONS"]
    assert options["socket_connect_timeout"] == 1.0
    assert options["socket_timeout"] == 2.0
    assert options["health_check_interval"] == 30
    assert options["retry"].get_retries() == 1
    assert "MAX_ENTRIES" not in options  # Redis has no entry limit; keys expire on their own


def test_redis_retries_a_dropped_connection_but_never_a_timeout(load):
    options = load(**production(DJANGO_CACHE="redis", REDIS_URL=REDIS_TLS_URL)).CACHES["default"]
    pool = redis.ConnectionPool.from_url(REDIS_TLS_URL, **options["OPTIONS"])
    retry = pool.make_connection().retry  # the policy a real connection ends up with
    assert retry.get_retries() == 1
    assert retry._supported_errors == (redis.exceptions.ConnectionError,)


def test_redis_cache_needs_a_redis_url(load):
    with pytest.raises(ImproperlyConfigured, match="needs REDIS_URL"):
        load(**production(DJANGO_CACHE="redis"))
    with pytest.raises(ImproperlyConfigured, match="needs REDIS_URL"):
        load(**production(DJANGO_CACHE="redis", REDIS_URL="  "))
    with pytest.raises(ImproperlyConfigured, match=r"redis:// or rediss://"):
        load(**production(DJANGO_CACHE="redis", REDIS_URL="https://cache-1.upstash.io"))


@pytest.mark.parametrize(
    "url",
    [
        "rediss://default:Secr/etPart@cache-1.upstash.io:6379",  # "/" ends the host part early
        "rediss://default:Secr#etPart@cache-1.upstash.io:6379",
        "rediss://default:123/Secret@cache-1.upstash.io:6379",  # would parse as port 123
        "rediss://default:123#Secret@cache-1.upstash.io:6379",
        "rediss://default:123?Secret@cache-1.upstash.io:6379",
        "rediss://",
        "rediss://default:Secret@:6379",
    ],
)
def test_a_malformed_redis_url_stops_startup_without_showing_it(load, url):
    with pytest.raises(ImproperlyConfigured, match="REDIS_URL is not a valid URL") as raised:
        load(**production(DJANGO_CACHE="redis", REDIS_URL=url))
    assert "Secr" not in str(raised.value)
    assert raised.value.__cause__ is None


def test_redis_without_tls_is_for_development_only(load):
    plain = "redis://localhost:6379/0"
    with pytest.raises(ImproperlyConfigured, match="rediss://"):
        load(**production(DJANGO_CACHE="redis", REDIS_URL=plain))
    dev = load(DATABASE_URL=URL, DJANGO_DEBUG="true", DJANGO_CACHE="redis", REDIS_URL=plain)
    assert dev.CACHES["default"]["LOCATION"] == plain


def test_redis_url_is_ignored_unless_the_redis_cache_is_chosen(load):
    s = load(**production(REDIS_URL="redis://plain-text-is-not-checked-here"))
    assert "locmem" in s.CACHES["default"]["BACKEND"]


def test_shared_caches_keep_each_deployment_apart(load):
    shared = {"DJANGO_CACHE": "redis", "REDIS_URL": REDIS_TLS_URL}
    on_vercel = load(**production(**shared, VERCEL_DEPLOYMENT_ID=" dpl_7Hd2 "))
    assert on_vercel.CACHES["default"]["KEY_PREFIX"] == "weather-routing:dpl_7Hd2"
    db = load(**production(DJANGO_CACHE="db", VERCEL_DEPLOYMENT_ID="dpl_7Hd2"))
    assert db.CACHES["default"]["KEY_PREFIX"] == "weather-routing:dpl_7Hd2"


def test_an_unknown_cache_name_is_an_error(load):
    with pytest.raises(ImproperlyConfigured, match="locmem, db or redis, got 'reddis'"):
        load(**production(DJANGO_CACHE="reddis"))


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
