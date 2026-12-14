import json
from datetime import UTC, datetime, timedelta

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient
from rest_framework.throttling import ScopedRateThrottle

from routing.api import views
from routing.api.errors import server_error
from routing.clients import routing_client
from routing.clients.routing_client import NoRouteError, Place, RoutingError
from routing.models import PlanSnapshot
from routing.services.demo import (
    DEMO_DESTINATION,
    DEMO_ORIGIN,
    demo_fetch_hourly,
    demo_providers,
)

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
CHICAGO = {"label": "Chicago, IL", "lat": 41.88, "lon": -87.63}
DENVER = {"label": "Denver, CO", "lat": 39.74, "lon": -104.99}


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    cache.clear()
    monkeypatch.setattr("django.utils.timezone.now", lambda: NOW)


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def built(monkeypatch):
    """Replace the pipeline with a recorder that returns a fixed plan."""
    seen = []

    def fake_build_plan(inp):
        seen.append(inp)
        return {"plan_id": "p1"}

    monkeypatch.setattr(views, "build_plan", fake_build_plan)
    return seen


def payload(**overrides):
    body = {
        "origin": CHICAGO,
        "destination": DENVER,
        "departure_utc": (NOW + timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
        "load_lb": 20_000,
        "interval_mi": 25,
    }
    return {**body, **overrides}


def iso(moment):
    return moment.isoformat().replace("+00:00", "Z")


def post(api, **overrides):
    return api.post("/api/plan", payload(**overrides), format="json")


def test_valid_request_returns_the_plan_and_builds_the_input(api, built):
    response = post(api)
    assert response.status_code == 200
    assert response.json() == {"plan_id": "p1"}
    (inp,) = built
    assert inp.origin == Place(**CHICAGO)
    assert inp.destination == Place(**DENVER)
    assert inp.departure_utc == NOW + timedelta(hours=1)
    assert inp.departure_utc.utcoffset() == timedelta(0)
    assert (inp.load_lb, inp.interval_mi) == (20_000, 25)


def test_offset_departure_is_converted_to_utc(api, built):
    post(api, departure_utc="2026-12-14T08:00:00-05:00")  # 13:00Z
    assert built[0].departure_utc == datetime(2026, 12, 14, 13, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("load", "ok"),
    [
        pytest.param(-1, False, id="minus-1"),
        pytest.param(0, True, id="0"),
        pytest.param(80_000, True, id="80000"),
        pytest.param(80_001, False, id="80001"),
        pytest.param(1.5, False, id="1.5"),
        pytest.param(True, False, id="true"),
        pytest.param("5000", False, id="string"),
    ],
)
def test_load_validation(api, built, load, ok):
    response = post(api, load_lb=load)
    assert response.status_code == (200 if ok else 400)
    if not ok:
        assert response.json()["error"] == "Check the highlighted fields"
        assert "load_lb" in response.json()["fields"]


@pytest.mark.parametrize(
    ("departure", "ok"),
    [
        pytest.param(iso(NOW - timedelta(minutes=15)), True, id="15-min-ago"),
        pytest.param(iso(NOW - timedelta(minutes=16)), False, id="16-min-ago"),
        pytest.param(iso(NOW + timedelta(days=7)), True, id="7-days"),
        pytest.param(iso(NOW + timedelta(days=7, minutes=1)), False, id="7-days-1-min"),
        pytest.param("2026-12-14T13:00:00", False, id="naive"),
        pytest.param("tomorrow", False, id="not-a-date"),
        pytest.param("2026-13-45T25:00:00Z", False, id="impossible-date"),
    ],
)
def test_departure_validation(api, built, departure, ok):
    response = post(api, departure_utc=departure)
    assert response.status_code == (200 if ok else 400)
    if not ok:
        assert "departure_utc" in response.json()["fields"]


@pytest.mark.parametrize(
    ("interval", "ok"), [(10, True), (25, True), (50, True), (30, False), (25.0, False)]
)
def test_interval_validation(api, built, interval, ok):
    response = post(api, interval_mi=interval)
    assert response.status_code == (200 if ok else 400)
    if not ok:
        assert "interval_mi" in response.json()["fields"]


def test_origin_equal_to_destination_is_rejected(api, built):
    response = post(api, destination=CHICAGO)
    assert response.status_code == 400
    assert "destination" in response.json()["fields"]
    near = {"label": "Nearby", "lat": 41.885, "lon": -87.63}  # about 0.35 mi away
    assert post(api, destination=near).status_code == 400


def test_nested_place_errors_use_dotted_field_names(api, built):
    response = post(api, origin={"label": "X", "lat": 91, "lon": 0})
    assert response.status_code == 400
    assert "origin.lat" in response.json()["fields"]
    assert post(api, origin={"label": "X"}).json()["fields"].keys() >= {"origin.lat", "origin.lon"}


def test_missing_fields_are_reported(api, built):
    response = api.post("/api/plan", {}, format="json")
    assert response.status_code == 400
    assert set(response.json()["fields"]) == {
        "origin",
        "destination",
        "departure_utc",
        "load_lb",
        "interval_mi",
    }


def test_demo_runs_the_plan_on_the_recorded_trip_and_providers(api, monkeypatch):
    seen = {}

    def fake_build_plan(inp, **kwargs):
        seen.update(inp=inp, **kwargs)
        return {"plan_id": "demo-1", "demo": kwargs["demo"]}

    monkeypatch.setattr(views, "build_plan", fake_build_plan)
    other = {"label": "Elsewhere", "lat": 30.0, "lon": -90.0}
    response = post(
        api, demo=True, origin=other, destination=CHICAGO, load_lb=45_000, interval_mi=10
    )
    assert response.status_code == 200
    assert response.json() == {"plan_id": "demo-1", "demo": True}
    inp = seen["inp"]
    assert inp.origin == DEMO_ORIGIN  # what the client sent is ignored
    assert inp.destination == DEMO_DESTINATION
    assert inp.departure_utc == NOW + timedelta(
        hours=1
    )  # but the user's departure, load, interval count
    assert (inp.load_lb, inp.interval_mi) == (45_000, 10)
    assert seen["demo"] is True
    assert seen["fetch_routes"] is demo_providers(inp.departure_utc).fetch_routes
    assert seen["fetch_hourly"].func is demo_fetch_hourly
    assert seen["fetch_hourly"].keywords == {"departure_utc": inp.departure_utc}


def test_a_live_request_does_not_use_the_demo_providers(api, monkeypatch):
    seen = {}
    monkeypatch.setattr(views, "build_plan", lambda inp, **kwargs: seen.update(kwargs) or {})
    assert post(api).status_code == 200
    assert seen == {}


def test_demo_still_validates_the_user_inputs(api, built):
    response = post(api, demo=True, load_lb=80_001)
    assert response.status_code == 400
    assert "load_lb" in response.json()["fields"]
    assert built == []


@pytest.mark.parametrize(
    ("error", "status", "message"),
    [
        (NoRouteError("none"), 422, "No truck route found between these places"),
        (RoutingError("down"), 502, "Route service is unavailable, try again"),
        (RuntimeError("boom"), 500, "Something went wrong, try again"),
    ],
    ids=["no-route", "routing-error", "other"],
)
def test_error_mapping(api, monkeypatch, caplog, error, status, message):
    def fail(inp):
        raise error

    monkeypatch.setattr(views, "build_plan", fail)
    response = post(api)
    assert response.status_code == status
    assert response.json() == {"error": message}
    if status == 500:
        assert "boom" not in response.content.decode()
        assert any(r.exc_info for r in caplog.records)  # the traceback is logged


def test_geocode_returns_a_plain_array(api, monkeypatch):
    places = [Place(f"Place {i}", 40.0 + i, -90.0) for i in range(7)]
    monkeypatch.setattr(routing_client, "geocode", lambda q: places)
    response = api.get("/api/geocode", {"q": "chic"})
    assert response.status_code == 200
    body = response.json()
    assert isinstance(body, list)
    assert len(body) == 5
    assert body[0] == {"label": "Place 0", "lat": 40.0, "lon": -90.0}


def test_geocode_short_query_returns_empty_without_a_call(api, monkeypatch):
    calls = []
    monkeypatch.setattr(routing_client, "geocode", lambda q: calls.append(q) or [])
    for query in ("", "ch", "  c "):
        response = api.get("/api/geocode", {"q": query})
        assert response.status_code == 200
        assert response.json() == []
    assert api.get("/api/geocode").json() == []
    assert calls == []


def test_geocode_routing_error_is_502(api, monkeypatch):
    def fail(q):
        raise RoutingError("down")

    monkeypatch.setattr(routing_client, "geocode", fail)
    response = api.get("/api/geocode", {"q": "chicago"})
    assert response.status_code == 502
    assert response.json() == {"error": "Place search is unavailable, try again"}


def test_plan_throttle_returns_429(api, built, monkeypatch):
    monkeypatch.setattr(
        ScopedRateThrottle, "THROTTLE_RATES", {"plan": "2/min", "geocode": "60/min"}
    )
    assert [post(api).status_code for _ in range(3)] == [200, 200, 429]
    assert api.get("/api/geocode", {"q": "ab"}).status_code == 200  # a separate scope


def test_geocode_throttle_returns_429(api, monkeypatch):
    monkeypatch.setattr(
        ScopedRateThrottle, "THROTTLE_RATES", {"plan": "30/min", "geocode": "1/min"}
    )
    assert api.get("/api/geocode", {"q": "ab"}).status_code == 200
    assert api.get("/api/geocode", {"q": "ab"}).status_code == 429


def test_health_is_unchanged(api):
    response = api.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_throttle_error_uses_the_error_shape(api, built, monkeypatch):
    monkeypatch.setattr(
        ScopedRateThrottle, "THROTTLE_RATES", {"plan": "1/min", "geocode": "60/min"}
    )
    post(api)
    response = post(api)
    assert response.status_code == 429
    assert response.json() == {"error": "Too many requests, wait a minute and retry"}
    assert "Retry-After" in response


def test_wrong_method_uses_the_error_shape(api):
    response = api.get("/api/plan")
    assert response.status_code == 405
    assert response.json() == {"error": "Method not allowed"}


def test_unreadable_body_uses_the_error_shape(api):
    response = api.post("/api/plan", "{not json", content_type="application/json")
    assert response.status_code == 400
    assert response.json() == {"error": "The request body is not valid JSON"}


def test_non_json_content_type_uses_the_error_shape(api):
    response = api.post("/api/plan", "a=b", content_type="application/x-www-form-urlencoded")
    assert response.status_code == 415
    assert response.json() == {"error": "Send the request as JSON"}


def test_heatmap_with_a_bad_plan_id_is_404(api):
    for plan_id in ("", "nope"):
        response = api.get("/api/heatmap", {"plan_id": plan_id})
        assert response.status_code == 404
        assert response.json() == {"error": "Plan not found"}


@pytest.mark.django_db
def test_heatmap_unknown_plan_is_404(api):
    response = api.get("/api/heatmap", {"plan_id": "11111111-1111-1111-1111-111111111111"})
    assert response.status_code == 404
    assert response.json() == {"error": "Plan not found"}


@pytest.mark.django_db
def test_heatmap_failure_is_a_json_500_and_is_not_cached(api, monkeypatch, caplog):
    plan_id = "33333333-3333-3333-3333-333333333333"
    PlanSnapshot.objects.create(id=plan_id, request={}, response={"plan_id": plan_id})

    def fail(response):
        raise RuntimeError("boom")

    monkeypatch.setattr(views, "build_heatmap", fail)
    response = api.get("/api/heatmap", {"plan_id": plan_id})
    assert response.status_code == 500
    assert response.json() == {"error": "Something went wrong, try again"}
    assert "boom" not in response.content.decode()
    assert any(r.exc_info for r in caplog.records)
    monkeypatch.setattr(
        views, "build_heatmap", lambda response: {"plan_id": plan_id, "partial": False}
    )
    assert api.get("/api/heatmap", {"plan_id": plan_id}).status_code == 200


@pytest.mark.parametrize("path", ["/api/nope", "/api/plan/", "/", "/api/heatmap/x"])
def test_unknown_urls_return_the_json_error_shape(api, path):
    response = api.get(path)
    assert response.status_code == 404
    assert response["Content-Type"] == "application/json"
    assert response.json() == {"error": "Not found"}


def test_the_server_error_handler_returns_json(rf):
    response = server_error(rf.get("/api/plan"))
    assert response.status_code == 500
    assert json.loads(response.content) == {"error": "Something went wrong, try again"}


@pytest.mark.django_db
def test_a_partial_heatmap_is_not_cached_so_a_retry_can_fill_it_in(api, monkeypatch):
    plan_id = "44444444-4444-4444-4444-444444444444"
    PlanSnapshot.objects.create(id=plan_id, request={}, response={"plan_id": plan_id})
    answers = [{"plan_id": plan_id, "partial": True}, {"plan_id": plan_id, "partial": False}]
    monkeypatch.setattr(views, "build_heatmap", lambda response: answers.pop(0))
    assert api.get("/api/heatmap", {"plan_id": plan_id}).json()["partial"] is True
    assert api.get("/api/heatmap", {"plan_id": plan_id}).json()["partial"] is False  # rebuilt
    assert api.get("/api/heatmap", {"plan_id": plan_id}).json()["partial"] is False  # now cached
    assert answers == []


@pytest.mark.django_db
def test_heatmap_is_cached_per_plan(api, monkeypatch):
    plan_id = "22222222-2222-2222-2222-222222222222"
    PlanSnapshot.objects.create(id=plan_id, request={}, response={"plan_id": plan_id})
    calls = []

    def fake_heatmap(response):
        calls.append(response)
        return {"plan_id": response["plan_id"], "hours": 49, "partial": False}

    monkeypatch.setattr(views, "build_heatmap", fake_heatmap)
    first = api.get("/api/heatmap", {"plan_id": plan_id})
    second = api.get("/api/heatmap", {"plan_id": plan_id})
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json() == {"plan_id": plan_id, "hours": 49, "partial": False}
    assert len(calls) == 1


def _throttled_statuses(api, monkeypatch, forwarded_for_values):
    rates = {"plan": "2/min", "geocode": "60/min"}
    monkeypatch.setattr(ScopedRateThrottle, "THROTTLE_RATES", rates)
    return [
        api.post(
            "/api/plan",
            payload(),
            format="json",
            HTTP_X_FORWARDED_FOR=value,
            REMOTE_ADDR="10.0.0.1",
        ).status_code
        for value in forwarded_for_values
    ]


SPOOFED = ["1.1.1.1, 9.9.9.9", "2.2.2.2, 9.9.9.9", "3.3.3.3, 9.9.9.9"]  # one real last address


def test_throttle_ignores_a_spoofed_first_forwarded_address(api, built, monkeypatch, settings):
    settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK, "NUM_PROXIES": 1}
    assert _throttled_statuses(api, monkeypatch, SPOOFED) == [200, 200, 429]


def test_throttle_without_proxy_count_trusts_the_header(api, built, monkeypatch, settings):
    """Why NUM_PROXIES is set in production: otherwise each spoofed value is a new bucket."""
    settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK, "NUM_PROXIES": None}
    assert _throttled_statuses(api, monkeypatch, SPOOFED) == [200, 200, 200]


def test_throttle_reads_the_single_address_vercel_sends(api, built, monkeypatch, settings):
    """Vercel replaces X-Forwarded-For with the client's address alone."""
    settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK, "NUM_PROXIES": 1}
    values = ["1.1.1.1", "2.2.2.2", "1.1.1.1", "2.2.2.2", "1.1.1.1"]
    assert _throttled_statuses(api, monkeypatch, values) == [200, 200, 200, 200, 429]


def test_throttle_with_proxy_count_still_separates_real_clients(api, built, monkeypatch, settings):
    settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK, "NUM_PROXIES": 1}
    statuses = _throttled_statuses(api, monkeypatch, ["1.1.1.1, 9.9.9.9", "1.1.1.1, 8.8.8.8"] * 2)
    assert statuses == [200, 200, 200, 200]  # two different last addresses, two buckets
