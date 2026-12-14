import itertools
import logging
import math
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from routing.clients import weather_client
from routing.clients.weather_client import FetchResult, HourlySeries, forecast_horizon
from routing.models import PlanSnapshot
from routing.services.demo import DEMO_DESTINATION, DEMO_ORIGIN, demo_providers
from routing.services.eta import TimeAnchor
from routing.services.geo import cumulative_miles, haversine_mi
from routing.services.plan_pipeline import (
    WEATHER_FAILED_NOTE,
    WEATHER_RATE_LIMITED_NOTE,
    PlanInput,
    build_plan,
)
from routing.services.recommend import checkpoint_miles as recommend_checkpoint_miles

DEPARTURE = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
CHICAGO = (41.88, -87.63)
DENVER = (39.74, -104.99)
POINT_COUNT = 200
FAR_NORTH_LAT = 48.0  # the fake forecast has no data above this latitude
STORM_LAT = 39.0  # the fake forecast has a 40 mph gust below this latitude


@dataclass(frozen=True)
class FakePlace:
    label: str
    lat: float
    lon: float


@dataclass(frozen=True)
class FakeRoute:
    points: list
    distance_mi: float
    duration_s: int
    anchors: list


def make_route(lat_offset: float, extra_mi: float = 0.0) -> FakeRoute:
    """A straight route between the cities, shifted north by `lat_offset` degrees."""
    points = [
        (
            CHICAGO[0] + (DENVER[0] - CHICAGO[0]) * i / (POINT_COUNT - 1) + lat_offset,
            CHICAGO[1] + (DENVER[1] - CHICAGO[1]) * i / (POINT_COUNT - 1),
        )
        for i in range(POINT_COUNT)
    ]
    distance = cumulative_miles(points)[-1]
    duration = int((distance + extra_mi) / 60 * 3600)
    return FakeRoute(points, distance, duration, [TimeAnchor(0, 0), TimeAnchor(distance, duration)])


def make_series(gust: float, tz: str = "America/Chicago") -> HourlySeries:
    start = int(DEPARTURE.timestamp()) - 3600
    times = tuple(start + 3600 * i for i in range(300))
    flat = (0.0,) * len(times)
    return HourlySeries(times, (gust,) * len(times), (5.0,) * len(times), flat, flat, tz)


class FakeWeather:
    def __init__(self):
        self.calls = []

    def __call__(self, points, until_utc):
        self.calls.append((list(points), until_utc))
        series = []
        for lat, _ in points:
            if lat > FAR_NORTH_LAT:
                series.append(None)
            else:
                series.append(make_series(40.0 if lat < STORM_LAT else 12.0))
        return FetchResult(series, http_calls=1)


class FakeRouting:
    def __init__(self, routes):
        self.routes = routes
        self.calls = 0

    def __call__(self, origin, destination, load_lb, departure_utc):
        self.calls += 1
        return list(self.routes)


def plan_input(**overrides) -> PlanInput:
    values = {
        "origin": FakePlace("Chicago, IL", *CHICAGO),
        "destination": FakePlace("Denver, CO", *DENVER),
        "departure_utc": DEPARTURE,
        "load_lb": 20_000,
        "interval_mi": 50,
    }
    return PlanInput(**{**values, **overrides})


def simplify_indices(points, tolerance):
    """Thins the path but, like Douglas-Peucker, always keeps both ends."""
    kept = list(range(0, len(points), 10))
    return kept if kept[-1] == len(points) - 1 else [*kept, len(points) - 1]


def run(routes, weather=None, **input_overrides):
    weather = weather or FakeWeather()
    routing = FakeRouting(routes)
    plan = build_plan(
        plan_input(**input_overrides),
        fetch_routes=routing,
        fetch_hourly=weather,
        simplify_indices=simplify_indices,
    )
    return plan, routing, weather


THREE_ROUTES = [make_route(0.0), make_route(-3.0, 100), make_route(10.0, 200)]


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()


# The frontend PlanResponse type (day2-contract.md), as a recursive spec. A tuple is a union.
LEVEL = ("Low", "Moderate", "High", "Severe", "No Travel", "Unknown")
NUMBER = (int, float)
WEATHER = {"gust_mph": (*NUMBER, None), "wind_mph": (*NUMBER, None),
           "rain_in_hr": (*NUMBER, None), "snow_in_hr": (*NUMBER, None)}  # fmt: skip
CHECKPOINT = {
    "index": int, "mile": NUMBER, "lat": NUMBER, "lon": NUMBER, "eta_utc": str,
    "tz": (str, None), "weather": (WEATHER, None),
    "levels": {"wind": LEVEL, "rain": LEVEL, "snow": LEVEL, "overall": LEVEL},
    "incomplete": bool, "reason": str,
}  # fmt: skip
SUMMARY = {
    "low_mi": NUMBER, "moderate_mi": NUMBER, "high_mi": NUMBER, "severe_mi": NUMBER,
    "no_travel_mi": NUMBER, "unknown_mi": NUMBER, "avg_risk": (*NUMBER, None),
    "worst": LEVEL, "coverage": NUMBER,
}  # fmt: skip
ROUTE = {
    "id": ("A", "B", "C"), "distance_mi": NUMBER, "duration_s": int,
    "geometry": [[NUMBER]], "stretches": [{"level": LEVEL, "path": [[NUMBER]]}],
    "truck_track": [([NUMBER], None)],
    "summary": SUMMARY, "checkpoints": [CHECKPOINT],
}  # fmt: skip
PLAN = {
    "plan_id": str, "departure_utc": str, "heatmap_start_utc": str, "load_lb": int,
    "interval_mi": (10, 25, 50),
    "demo": bool, "routes": [ROUTE],
    "recommendation": {
        "recommended_id": ("A", "B", "C", None), "ranked_ids": [("A", "B", "C")],
        "reason": str, "no_safe_route": bool, "insufficient_forecast": bool,
    },
    "notes": [str],
}  # fmt: skip


def check(value, spec, path="plan"):
    """Assert `value` has exactly the shape and types of `spec`."""
    if isinstance(spec, dict):
        assert isinstance(value, dict), path
        assert set(value) == set(spec), f"{path}: keys {sorted(value)} != {sorted(spec)}"
        for key, sub in spec.items():
            check(value[key], sub, f"{path}.{key}")
    elif isinstance(spec, list):
        assert isinstance(value, list), path
        for i, item in enumerate(value):
            check(item, spec[0], f"{path}[{i}]")
    elif isinstance(spec, tuple):
        assert any(_matches(value, option) for option in spec), f"{path}: {value!r} not in {spec}"
    else:
        assert _matches(value, spec), f"{path}: {value!r} is not {spec}"


def _matches(value, option) -> bool:
    if option is None:
        return value is None
    if isinstance(option, dict | list):
        try:
            check(value, option)
        except AssertionError:
            return False
        return True
    if isinstance(option, type):
        return isinstance(value, option) and not (isinstance(value, bool) and option is not bool)
    return value == option


@pytest.mark.django_db
def test_three_routes_match_the_frontend_response_shape():
    plan, _, _ = run(THREE_ROUTES)
    check(plan, PLAN)
    assert [r["id"] for r in plan["routes"]] == ["A", "B", "C"]
    assert plan["demo"] is False
    assert plan["departure_utc"] == "2026-12-15T12:00:00Z"
    assert (plan["load_lb"], plan["interval_mi"]) == (20_000, 50)
    assert plan["notes"] == []
    first = plan["routes"][0]["geometry"][0]
    assert first == [round(CHICAGO[1], 5), round(CHICAGO[0], 5)]  # [lon, lat]
    etas = [c["eta_utc"] for c in plan["routes"][0]["checkpoints"]]
    assert etas[0] == "2026-12-15T12:00:00Z"
    assert etas == sorted(etas)
    assert plan["routes"][0]["checkpoints"][0]["tz"] == "America/Chicago"


@pytest.mark.django_db
def test_recommendation_follows_the_ranking():
    plan, _, _ = run(THREE_ROUTES)
    rec = plan["recommendation"]
    assert rec["ranked_ids"][0] == rec["recommended_id"]
    assert sorted(rec["ranked_ids"]) == ["A", "B", "C"]
    # B runs through the 40 mph gusts (High at 20,000 lb); C has no forecast at all.
    assert rec["recommended_id"] == "A"
    assert rec["ranked_ids"] == ["A", "B", "C"]
    assert rec["reason"].startswith("Route A: ")
    summaries = {r["id"]: r["summary"] for r in plan["routes"]}
    assert summaries["B"]["high_mi"] > 0
    assert summaries["A"]["high_mi"] == 0


@pytest.mark.django_db
def test_route_without_weather_is_unknown():
    plan, _, _ = run(THREE_ROUTES)
    route_c = plan["routes"][2]
    assert route_c["summary"]["coverage"] == 0.0
    assert route_c["summary"]["unknown_mi"] == pytest.approx(route_c["distance_mi"], abs=0.1)
    assert route_c["summary"]["avg_risk"] is None
    assert route_c["summary"]["worst"] == "Unknown"
    for cp in route_c["checkpoints"]:
        assert cp["weather"] is None
        assert cp["tz"] is None
        assert cp["levels"] == dict.fromkeys(("wind", "rain", "snow", "overall"), "Unknown")
        assert cp["reason"] == "No forecast at this checkpoint's arrival time"
        assert cp["incomplete"] is False
    assert plan["routes"][0]["summary"]["coverage"] == 1.0


@pytest.mark.django_db
def test_weather_is_fetched_once_for_every_checkpoint_until_the_last_eta():
    plan, _, weather = run(THREE_ROUTES)
    assert len(weather.calls) == 1
    points, until = weather.calls[0]
    assert len(points) == sum(len(r["checkpoints"]) for r in plan["routes"])
    latest = max(c["eta_utc"] for r in plan["routes"] for c in r["checkpoints"])
    latest = datetime.fromisoformat(latest.replace("Z", "+00:00"))
    # The same horizon as the heatmap, or the last ETA when that is later.
    assert until == max(latest, forecast_horizon(DEPARTURE))
    assert until == DEPARTURE + timedelta(hours=48)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("count", "notes"),
    [(2, ["Only 2 distinct routes found"]), (1, ["Only 1 route found"]), (3, [])],
)
def test_note_when_fewer_than_three_routes(count, notes):
    plan, _, _ = run(THREE_ROUTES[:count])
    assert plan["notes"] == notes
    assert len(plan["routes"]) == count
    check(plan, PLAN)


class FailingSecondHalf(FakeWeather):
    """Answers every other point and fails the rest, like a 429 that cut a fetch short."""

    def __init__(self, rate_limited):
        super().__init__()
        self.rate_limited = rate_limited

    def __call__(self, points, until_utc):
        result = super().__call__(points, until_utc)
        series = [s if i % 2 == 0 else None for i, s in enumerate(result.series)]
        return FetchResult(
            series,
            http_calls=2,
            locations=len(series),
            rate_limited=self.rate_limited,
            incomplete=True,
        )


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("rate_limited", "note"),
    [(True, WEATHER_RATE_LIMITED_NOTE), (False, WEATHER_FAILED_NOTE)],
    ids=["429", "other-failure"],
)
def test_failed_weather_adds_a_note_and_leaves_unknowns(rate_limited, note):
    plan, _, _ = run(THREE_ROUTES[:2], weather=FailingSecondHalf(rate_limited))
    assert plan["notes"] == ["Only 2 distinct routes found", note]
    assert note.endswith("Try again later.")
    for route in plan["routes"]:
        summary = route["summary"]
        assert summary["unknown_mi"] > 0
        assert summary["coverage"] < 1
        assert any(c["levels"]["overall"] == "Unknown" for c in route["checkpoints"])
        assert any(c["levels"]["overall"] != "Unknown" for c in route["checkpoints"])
    check(plan, PLAN)


@pytest.mark.django_db
def test_complete_weather_adds_no_weather_note():
    plan, _, _ = run(THREE_ROUTES)
    assert plan["notes"] == []


@pytest.mark.django_db
def test_snapshot_is_saved():
    plan, _, _ = run(THREE_ROUTES)
    snapshot = PlanSnapshot.objects.get(pk=plan["plan_id"])
    assert snapshot.response == plan
    assert snapshot.request == {
        "origin": {"label": "Chicago, IL", "lat": CHICAGO[0], "lon": CHICAGO[1]},
        "destination": {"label": "Denver, CO", "lat": DENVER[0], "lon": DENVER[1]},
        "departure_utc": "2026-12-15T12:00:00Z",
        "load_lb": 20_000,
        "interval_mi": 50,
        "demo": False,
    }


@pytest.mark.django_db
def test_log_line_has_the_weather_call_count(caplog):
    with caplog.at_level(logging.INFO, logger="routing.services.plan_pipeline"):
        plan, _, _ = run(THREE_ROUTES)
    (line,) = [r.getMessage() for r in caplog.records if "plan_id=" in r.getMessage()]
    assert f"plan_id={plan['plan_id']}" in line
    assert "routes=3" in line
    assert "weather_http_calls=1" in line
    assert "weather_locations=" in line
    assert "routing_ms=" in line
    assert "weather_ms=" in line
    assert "unknown_checkpoints=" in line
    assert "elapsed_ms=" in line


@pytest.mark.django_db
def test_second_identical_plan_reuses_the_cached_routes():
    routing = FakeRouting(THREE_ROUTES)
    kwargs = {
        "fetch_routes": routing,
        "fetch_hourly": FakeWeather(),
        "simplify_indices": simplify_indices,
    }
    build_plan(plan_input(), **kwargs)
    build_plan(plan_input(), **kwargs)
    assert routing.calls == 1
    build_plan(plan_input(load_lb=30_000), **kwargs)
    assert routing.calls == 2  # the load is part of the key
    build_plan(plan_input(departure_utc=DEPARTURE + timedelta(hours=1)), **kwargs)
    assert routing.calls == 3  # so is the departure hour
    build_plan(plan_input(departure_utc=DEPARTURE + timedelta(minutes=10)), **kwargs)
    assert routing.calls == 3  # but not the minutes


def _joined(stretches):
    """The stretch paths as one polyline, checking each end meets the next start."""
    path = list(stretches[0]["path"])
    for stretch in stretches[1:]:
        assert stretch["path"][0] == path[-1], "stretches must share their end points"
        path.extend(stretch["path"][1:])
    return path


@pytest.mark.django_db
def test_stretches_cover_the_route_without_gaps():
    plan, _, _ = run(THREE_ROUTES)
    for route in plan["routes"]:
        stretches = route["stretches"]
        check(stretches, [{"level": LEVEL, "path": [[NUMBER]]}], "stretches")
        path = _joined(stretches)
        assert path[0] == route["geometry"][0]
        assert path[-1] == route["geometry"][-1]
        assert all(len(s["path"]) >= 2 for s in stretches)
        assert all(a["level"] != b["level"] for a, b in zip(stretches, stretches[1:], strict=False))


@pytest.mark.django_db
def test_stretch_levels_follow_the_checkpoints():
    plan, _, _ = run(THREE_ROUTES)
    levels = {r["id"]: [s["level"] for s in r["stretches"]] for r in plan["routes"]}
    assert levels["A"] == ["Low"]  # one level all the way, so one merged stretch
    assert levels["C"] == ["Unknown"]
    assert "High" in levels["B"]  # B runs into the 40 mph gusts at load 20,000


@pytest.mark.django_db
def test_stretch_boundaries_sit_halfway_between_checkpoints():
    route = THREE_ROUTES[1]
    plan, _, _ = run([route])
    (summary,) = [r["summary"] for r in plan["routes"]]
    checkpoints = plan["routes"][0]["checkpoints"]
    stretches = plan["routes"][0]["stretches"]
    levels = [c["levels"]["overall"] for c in checkpoints]
    assert [s["level"] for s in stretches] == [k for k, _ in itertools.groupby(levels)]
    # The miles of each level from the checkpoints match the summary, so the cuts agree with it.
    owned = recommend_checkpoint_miles([c["mile"] for c in checkpoints])
    high = sum(m for m, lv in zip(owned, levels, strict=True) if lv == "High")
    assert summary["high_mi"] == pytest.approx(high, abs=0.1)


@pytest.mark.django_db
def test_demo_plan_uses_the_recorded_trip_and_weather():
    providers = demo_providers(DEPARTURE)
    inp = plan_input(origin=DEMO_ORIGIN, destination=DEMO_DESTINATION, load_lb=35_000)
    plan = build_plan(
        inp, fetch_routes=providers.fetch_routes, fetch_hourly=providers.fetch_hourly, demo=True
    )
    check(plan, PLAN)
    assert plan["demo"] is True
    assert len(plan["routes"]) == 3
    assert plan["routes"][0]["checkpoints"][0]["eta_utc"] == "2026-12-15T12:00:00Z"
    levels = {c["levels"]["overall"] for r in plan["routes"] for c in r["checkpoints"]}
    assert "Severe" in levels or "No Travel" in levels  # the storm is the point of the demo
    assert PlanSnapshot.objects.get(pk=plan["plan_id"]).request["demo"] is True


@pytest.mark.django_db
def test_demo_routes_are_cached_apart_from_live_routes():
    live = FakeRouting(THREE_ROUTES)
    build_plan(
        plan_input(),
        fetch_routes=live,
        fetch_hourly=FakeWeather(),
        simplify_indices=simplify_indices,
    )
    demo_routing = FakeRouting(THREE_ROUTES[:2])
    plan = build_plan(
        plan_input(),
        fetch_routes=demo_routing,
        fetch_hourly=FakeWeather(),
        simplify_indices=simplify_indices,
        demo=True,
    )
    assert demo_routing.calls == 1  # not served from the live entry for the same trip
    assert len(plan["routes"]) == 2


def _first_null(track):
    return next((i for i, p in enumerate(track) if p is None), len(track))


@pytest.mark.django_db
def test_truck_track_starts_at_the_origin_and_ends_after_arrival():
    plan, _, _ = run(THREE_ROUTES)
    assert plan["heatmap_start_utc"] == "2026-12-15T12:00:00Z"
    for route, raw in zip(plan["routes"], THREE_ROUTES, strict=True):
        track = route["truck_track"]
        assert len(track) == 49
        assert track[0] == route["geometry"][0]  # frame 0 is the departure itself
        arrived_at = int(raw.duration_s // 3600) + 1  # the first frame after departure + duration
        assert _first_null(track) == arrived_at
        assert all(p is None for p in track[arrived_at:])
        last = track[arrived_at - 1]
        end = (raw.points[-1][1], raw.points[-1][0])
        assert haversine_mi((last[1], last[0]), (end[1], end[0])) < 62  # under an hour away
        miles = [haversine_mi((p[1], p[0]), raw.points[0]) for p in track[:arrived_at]]
        assert miles == sorted(miles)  # the truck only moves forward


@pytest.mark.django_db
def test_truck_track_with_a_mid_hour_departure():
    departure = datetime(2026, 12, 15, 14, 20, tzinfo=UTC)
    plan, _, _ = run(THREE_ROUTES[:1], departure_utc=departure)
    track = plan["routes"][0]["truck_track"]
    raw = THREE_ROUTES[0]
    assert plan["heatmap_start_utc"] == "2026-12-15T14:00:00Z"
    assert track[0] == plan["routes"][0]["geometry"][0]  # 14:00 is before departure: the origin
    # Frame 1 is 15:00, 40 minutes after departure: about 40 miles along at 60 mph.
    moved = haversine_mi((track[1][1], track[1][0]), raw.points[0])
    assert moved == pytest.approx(40, abs=2)
    first_null = int((raw.duration_s + 20 * 60) // 3600) + 1  # frame t is t h - 20 min after
    assert _first_null(track) == first_null


@pytest.mark.django_db
def test_a_plan_with_three_long_dense_routes_is_built_quickly():
    """Guards against quadratic work on 12k-point routes. The bound is loose."""
    points = 12_000
    routes = []
    for offset in (0.0, 1.5, -1.5):
        wiggle = [
            (
                CHICAGO[0]
                + (DENVER[0] - CHICAGO[0]) * i / points
                + offset
                + 0.2 * math.sin(i / 90),
                CHICAGO[1] + (DENVER[1] - CHICAGO[1]) * i / points + 0.0002 * (i % 7),
            )
            for i in range(points + 1)
        ]
        distance = cumulative_miles(wiggle)[-1]
        duration = int(distance / 60 * 3600)
        anchors = [TimeAnchor(0, 0), TimeAnchor(distance, duration)]
        routes.append(FakeRoute(wiggle, distance, duration, anchors))
    started = time.perf_counter()
    plan = build_plan(
        plan_input(interval_mi=10), fetch_routes=FakeRouting(routes), fetch_hourly=FakeWeather()
    )
    assert time.perf_counter() - started < 5
    assert [len(r["stretches"]) >= 1 for r in plan["routes"]] == [True] * 3


def _pin_clock(monkeypatch, now: datetime) -> None:
    """Make the weather client's `datetime.now()` return `now`."""

    class PinnedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now

    monkeypatch.setattr(weather_client, "datetime", PinnedDatetime)


def _forecast_server(now: datetime, *, rate_limit_first: bool = False):
    """A fake Open-Meteo that honours forecast_hours and past_hours, with calm weather."""
    requests: list[tuple[list[float], list[float]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        lats = [float(v) for v in params["latitude"].split(",")]
        lons = [float(v) for v in params["longitude"].split(",")]
        requests.append((lats, lons))
        if rate_limit_first and len(requests) == 1:
            return httpx.Response(429)
        first = int(now.replace(minute=0, second=0, microsecond=0).timestamp())
        first -= int(params["past_hours"]) * 3600
        rows = int(params["past_hours"]) + int(params["forecast_hours"])
        hourly = {
            "time": [first + 3600 * i for i in range(rows)],
            "wind_gusts_10m": [12.0] * rows,
            "wind_speed_10m": [5.0] * rows,
            "rain": [0.0] * rows,
            "showers": [0.0] * rows,
            "snowfall": [0.0] * rows,
        }
        body = [
            {"hourly": hourly, "timezone": "UTC", **({"location_id": i} if i else {})}
            for i in range(len(lats))
        ]
        return httpx.Response(200, json=body)

    return requests, handler


REAL_CLIENT = httpx.Client


def _install_server(monkeypatch, handler):
    """Make the weather client talk to `handler` instead of the network."""
    monkeypatch.setattr(
        weather_client.httpx,
        "Client",
        lambda **kwargs: REAL_CLIENT(transport=httpx.MockTransport(handler)),
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    "now",
    [datetime(2026, 12, 15, 11, 59, 1, tzinfo=UTC), datetime(2026, 12, 15, 12, 0, 1, tzinfo=UTC)],
    ids=["59-seconds-before-the-hour", "1-second-after-the-hour"],
)
def test_a_plan_then_its_heatmap_share_cached_cells_and_a_429_leaves_the_heatmap_partial(
    monkeypatch, now
):
    _pin_clock(monkeypatch, now)
    requests, handler = _forecast_server(now)
    _install_server(monkeypatch, handler)
    departure = now + timedelta(hours=2)
    plan = build_plan(
        plan_input(departure_utc=departure),
        fetch_routes=FakeRouting(THREE_ROUTES),
        fetch_hourly=weather_client.fetch_hourly,
    )
    plan_cells = {cell for lats, lons in requests for cell in zip(lats, lons, strict=True)}
    assert plan["notes"] == [] and requests

    # The heatmap's first request is rate limited. Cells the plan already fetched come from the
    # cache; the others stay Unknown and the heatmap is partial and not cached.
    requests.clear()
    limited_requests, limited_handler = _forecast_server(now, rate_limit_first=True)
    _install_server(monkeypatch, limited_handler)
    api = APIClient()
    first = api.get("/api/heatmap", {"plan_id": plan["plan_id"]})
    assert first.status_code == 200
    heatmap = first.json()
    assert heatmap["partial"] is True
    grid_cells = {
        weather_client._cell(c)
        for c in zip(heatmap["cells"]["lat"], heatmap["cells"]["lon"], strict=True)
    }
    missing = grid_cells - plan_cells
    assert plan_cells & grid_cells  # the plan and the heatmap do share cells
    asked = {c for lats, lons in limited_requests for c in zip(lats, lons, strict=True)}
    assert asked and asked <= missing  # nothing the plan fetched is asked for again
    assert len(limited_requests) == 1  # the 429 stops the other requests
    assert -1 in heatmap["levels"]["overall"]
    assert any(level != -1 for level in heatmap["levels"]["overall"])

    # A retry asks for exactly the missing cells and completes the heatmap.
    retry_requests, retry_handler = _forecast_server(now)
    _install_server(monkeypatch, retry_handler)
    second = api.get("/api/heatmap", {"plan_id": plan["plan_id"]}).json()
    assert second["partial"] is False
    assert {c for lats, lons in retry_requests for c in zip(lats, lons, strict=True)} == missing
    assert -1 not in second["levels"]["overall"]

    # Now it is cached: no further request.
    retry_requests.clear()
    assert api.get("/api/heatmap", {"plan_id": plan["plan_id"]}).json() == second
    assert retry_requests == []
