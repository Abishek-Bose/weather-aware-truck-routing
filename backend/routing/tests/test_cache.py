import logging
from datetime import timedelta

import fakeredis
import pytest
import redis
from django.core.cache import cache
from django.core.cache.backends.redis import RedisCacheClient
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from routing import cache as safe_cache
from routing.api import views
from routing.cache import PAUSE_AFTER_FAILURE_S

REDIS_URL = "rediss://default:not-a-real-password@cache-1.upstash.io:6379"
PREFIX = b"weather-routing:local:1:"  # Django's key: prefix, version, key


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(safe_cache, "monotonic", lambda: now[0])
    monkeypatch.setattr(safe_cache, "_paused_until", 0.0)
    return now


@pytest.fixture
def server():
    return fakeredis.FakeServer()


@pytest.fixture
def redis_caches(load, server):
    """CACHES as the production settings build it, on an in-memory Redis instead of the network."""
    settings = load(
        DJANGO_SECRET_KEY="x" * 60,
        DATABASE_URL="postgres://user:pw@db.example.com:5432/app",
        DJANGO_CACHE="redis",
        REDIS_URL=REDIS_URL,
    )
    caches = settings.CACHES
    caches["default"]["OPTIONS"].update(
        connection_class=fakeredis.FakeRedisConnection,
        server=server,
        # The fake server never answers CLIENT SETINFO, which redis-py sends on connect.
        driver_info=None,
    )
    return caches


def stored(server):
    keys = fakeredis.FakeRedis(server=server).scan_iter()
    return {key.removeprefix(PREFIX).decode() for key in keys}


def test_values_round_trip_with_the_production_options(redis_caches, server):
    with override_settings(CACHES=redis_caches):
        cache.set("a", {"wind": [1.5, None]}, 60)
        assert cache.set_many({"b": [1, 2], "c": "x"}, 120) == []
        assert cache.get("a") == {"wind": [1.5, None]}
        assert cache.get("missing", "default") == "default"
        assert cache.get_many(["a", "b", "missing"]) == {"a": {"wind": [1.5, None]}, "b": [1, 2]}
    assert stored(server) == {"a", "b", "c"}
    raw = fakeredis.FakeRedis(server=server)
    assert 0 < raw.ttl(PREFIX + b"a") <= 60
    assert 60 < raw.ttl(PREFIX + b"b") <= 120  # set_many sets an expiry on every key


def test_when_redis_fails_reads_miss_and_writes_are_skipped(redis_caches, server, caplog):
    server.connected = False
    with (
        override_settings(CACHES=redis_caches),
        caplog.at_level(logging.WARNING, logger="routing.cache"),
    ):
        assert cache.get("a") is None
        assert cache.get("a", "default") == "default"
        assert cache.get_many(["a", "b"]) == {}
        cache.set("a", 1)
        assert cache.set_many({"a": 1, "b": 2}) == ["a", "b"]
    (record,) = caplog.records  # the pause after the first failure spares the other calls
    assert record.getMessage().startswith("Redis get failed (ConnectionError: ")
    assert record.getMessage().endswith("; using no cache for 30 s")


@pytest.mark.parametrize(
    "error",
    [
        redis.exceptions.TimeoutError("Timeout reading from cache-1.upstash.io:6379"),
        redis.exceptions.AuthenticationError("WRONGPASS invalid username-password pair"),
        redis.exceptions.ResponseError("ERR max requests limit exceeded. Limit: 500000"),
        redis.exceptions.ExecAbortError("EXECABORT Transaction discarded\r\nbecause of errors."),
    ],
    ids=["timeout", "auth", "over-quota", "aborted-pipeline"],
)
def test_every_kind_of_redis_error_is_a_miss(redis_caches, monkeypatch, caplog, error):
    def fail(*args, **kwargs):
        raise error

    for name in ("get", "get_many", "set", "set_many"):
        monkeypatch.setattr(RedisCacheClient, name, fail)
    calls = [
        lambda: cache.get("a", "default"),
        lambda: cache.get_many(["a"]),
        lambda: cache.set("a", 1),
        lambda: cache.set_many({"a": 1}),
    ]
    results = []
    with (
        override_settings(CACHES=redis_caches),
        caplog.at_level(logging.WARNING, logger="routing.cache"),
    ):
        for call in calls:
            safe_cache._paused_until = 0.0  # end the pause, so each call reaches Redis
            results.append(call())
    assert results == ["default", {}, None, ["a"]]
    messages = [record.getMessage() for record in caplog.records]
    assert len(messages) == 4
    assert all(f"({type(error).__name__}: " in message for message in messages)
    assert not any("\n" in message or "\r" in message for message in messages)


def test_redis_is_left_alone_for_the_pause_then_used_again(redis_caches, server, clock):
    server.connected = False
    with override_settings(CACHES=redis_caches):
        assert cache.get("a") is None  # fails and starts the pause
        server.connected = True
        clock[0] += PAUSE_AFTER_FAILURE_S - 0.1
        cache.set("a", 1)
        assert stored(server) == set()  # still paused: nothing was sent
        clock[0] += 0.1
        cache.set("a", 1)
        assert cache.get("a") == 1


def test_the_pause_is_shared_by_every_cache_object_in_the_process(redis_caches, server):
    server.connected = False
    with override_settings(CACHES=redis_caches):
        from django.core.cache import caches

        first = caches.create_connection("default")
        assert first.get("a") is None
        server.connected = True
        second = caches.create_connection("default")  # as a new thread would get
        second.set("a", 1)
        assert stored(server) == set()


def test_errors_that_are_not_from_redis_still_raise(redis_caches, server):
    with (
        override_settings(CACHES=redis_caches),
        pytest.raises(AttributeError, match="local object"),
    ):
        cache.set("a", lambda: None)  # a bug in the caller, not an outage
    assert safe_cache._paused_until == 0.0


def demo_request():
    departure = (timezone.now() + timedelta(hours=1)).replace(microsecond=0)
    return {
        "origin": {"label": "Chicago, IL", "lat": 41.88, "lon": -87.63},
        "destination": {"label": "Denver, CO", "lat": 39.74, "lon": -104.99},
        "departure_utc": departure.isoformat().replace("+00:00", "Z"),
        "load_lb": 45_000,
        "interval_mi": 25,
        "demo": True,
    }


def without_id(response):
    return {key: value for key, value in response.items() if key != "plan_id"}


def plan_and_heatmap(api):
    plan = api.post("/api/plan", demo_request(), format="json")
    assert plan.status_code == 200
    heatmap = api.get("/api/heatmap", {"plan_id": plan.json()["plan_id"]})
    assert heatmap.status_code == 200
    return plan.json(), heatmap.json()


@pytest.mark.django_db
def test_a_plan_and_its_heatmap_work_with_redis_down_and_are_shared_with_redis_up(
    redis_caches, server, monkeypatch, clock
):
    api = APIClient()
    with override_settings(CACHES=redis_caches):
        server.connected = False
        down_plan, down_heatmap = plan_and_heatmap(api)

        server.connected = True
        clock[0] += PAUSE_AFTER_FAILURE_S
        up_plan, up_heatmap = plan_and_heatmap(api)
        assert up_plan["recommendation"] == down_plan["recommendation"]
        assert without_id(up_heatmap) == without_id(down_heatmap)
        kinds = {key.split(":")[0] for key in stored(server)}
        assert {"routes", "heatmap"} <= kinds
        assert any(kind.startswith("throttle_") for kind in kinds)

        def no_rebuild(response):
            raise AssertionError("the heatmap should come from Redis")

        monkeypatch.setattr(views, "build_heatmap", no_rebuild)
        again = api.get("/api/heatmap", {"plan_id": up_plan["plan_id"]})
        assert again.json() == up_heatmap
