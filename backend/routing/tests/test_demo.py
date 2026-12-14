import inspect
from datetime import UTC, datetime, timedelta

import pytest
from django.core.cache import cache

from routing.clients import routing_client, weather_client
from routing.clients.weather_client import weather_at
from routing.services import demo, eta, risk
from routing.services.demo import (
    DEMO_DESTINATION,
    DEMO_ORIGIN,
    demo_fetch_hourly,
    demo_fetch_routes,
    demo_providers,
)
from routing.services.geo import haversine_mi, sample_checkpoints
from routing.services.plan_pipeline import PlanInput, build_plan

DEPARTURE = datetime(2026, 12, 15, 12, 30, tzinfo=UTC)
UNTIL = DEPARTURE + timedelta(hours=40)
DEMO_LOAD_LB = 35_000  # the load the frontend's demo button uses


def routes():
    return demo_fetch_routes(DEMO_ORIGIN, DEMO_DESTINATION, 20_000, DEPARTURE)


def scored(route, interval_mi, load_lb, departure=DEPARTURE):
    """(checkpoint, risk) for every checkpoint of a route, the way the pipeline scores it."""
    checkpoints = sample_checkpoints(route.points, interval_mi, total_mi=route.distance_mi)
    etas = eta.checkpoint_etas(departure, route.anchors, [c.mile for c in checkpoints])
    fetched = demo_providers(departure).fetch_hourly(
        [(c.lat, c.lon) for c in checkpoints], until_utc=UNTIL
    )
    return [
        (c, risk.classify(weather_at(series, moment), load_lb))
        for c, moment, series in zip(checkpoints, etas, fetched.series, strict=True)
    ]


def test_signatures_match_the_real_clients():
    def names(function):
        return list(inspect.signature(function).parameters)

    assert names(demo_fetch_routes) == names(routing_client.fetch_routes)[:4]
    assert names(demo_fetch_hourly)[:2] == names(weather_client.fetch_hourly)[:2]
    providers = demo_providers(DEPARTURE)
    assert names(providers.fetch_hourly)[:2] == ["points", "until_utc"]
    result = providers.fetch_hourly([(41.9, -87.6)], until_utc=UNTIL)
    assert isinstance(result, weather_client.FetchResult)
    assert result.http_calls == 0


def test_routes_are_the_three_recorded_ones_whatever_the_request():
    other = routing_client.Place("Elsewhere", 10.0, 10.0)
    first = routes()
    assert [round(r.distance_mi, 1) for r in first] == [1005.6, 1166.5, 1338.3]
    assert demo_fetch_routes(other, other, 80_000, DEPARTURE + timedelta(days=3)) == first
    assert (DEMO_ORIGIN.label, DEMO_DESTINATION.label) == ("Chicago, IL", "Denver, CO")


def plan(load_lb=35_000, interval_mi=25, departure=DEPARTURE):
    """The full pipeline on the demo providers, as the API runs it for `demo: true`."""
    providers = demo_providers(departure)
    inp = PlanInput(DEMO_ORIGIN, DEMO_DESTINATION, departure, load_lb, interval_mi)
    return build_plan(
        inp, fetch_routes=providers.fetch_routes, fetch_hourly=providers.fetch_hourly, demo=True
    )


def miles(plan_response, key):
    return {r["id"]: r["summary"][key] for r in plan_response["routes"]}


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()


@pytest.mark.django_db
@pytest.mark.parametrize("interval", [10, 25, 50])
@pytest.mark.parametrize("hours_later", [0, 1.5, 3, 4.5, 6])
def test_the_default_demo_recommends_a_route_with_risk_but_no_no_travel(interval, hours_later):
    result = plan(DEMO_LOAD_LB, interval, DEPARTURE + timedelta(hours=hours_later))
    rec = result["recommendation"]
    assert rec["recommended_id"] is not None
    assert not rec["no_safe_route"]
    assert rec["reason"].startswith(f"Route {rec['recommended_id']}:")
    picked = rec["recommended_id"]
    no_travel = miles(result, "no_travel_mi")
    assert no_travel[picked] == 0
    assert miles(result, "high_mi")[picked] + miles(result, "severe_mi")[picked] > 0
    assert any(mi > 0 for route, mi in no_travel.items() if route != picked)


@pytest.mark.django_db
def test_the_default_demo_reason_names_the_no_travel_miles():
    reason = plan()["recommendation"]["reason"]
    assert " 0 No Travel mi vs " in reason


@pytest.mark.django_db
def test_20000_and_45000_lb_give_visibly_different_plans():
    light, heavy = plan(20_000), plan(45_000)
    assert miles(light, "no_travel_mi") != miles(heavy, "no_travel_mi")
    assert all(mi == 0 for r, mi in miles(light, "no_travel_mi").items() if r != "C")
    assert light["recommendation"]["reason"] != heavy["recommendation"]["reason"]
    levels = [
        [c["levels"]["wind"] for r in p["routes"] for c in r["checkpoints"]] for p in (light, heavy)
    ]
    assert levels[0] != levels[1]


def test_the_storm_has_both_severe_and_no_travel_levels():
    levels = {r.overall for route in routes() for _, r in scored(route, 25, 20_000)}
    assert {risk.Level.SEVERE, risk.Level.NO_TRAVEL} <= levels


def test_a_heavier_load_changes_at_least_one_wind_level():
    changed = 0
    for route in routes():
        light = scored(route, 25, 20_000)
        heavy = scored(route, 25, 45_000)
        changed += sum(a.wind != b.wind for (_, a), (_, b) in zip(light, heavy, strict=True))
    assert changed > 0


@pytest.mark.parametrize("interval", [10, 25, 50])
def test_every_checkpoint_gets_a_forecast(interval):
    for route in routes():
        checkpoints = sample_checkpoints(route.points, interval, total_mi=route.distance_mi)
        fetched = demo_providers(DEPARTURE).fetch_hourly(
            [(c.lat, c.lon) for c in checkpoints], until_utc=UNTIL
        )
        etas = eta.checkpoint_etas(DEPARTURE, route.anchors, [c.mile for c in checkpoints])
        assert all(s is not None for s in fetched.series)
        assert all(weather_at(s, t) is not None for s, t in zip(fetched.series, etas, strict=True))
        assert all(r.overall is not None for _, r in scored(route, interval, 20_000))


def test_the_recorded_grid_is_close_to_every_route_point():
    for route in routes():
        for point in route.points[::50]:
            cell = demo._nearest_cell(point)
            assert haversine_mi(point, (cell["lat"], cell["lon"])) <= 25


@pytest.mark.parametrize(
    "departure",
    [
        DEPARTURE,
        datetime(2026, 12, 15, 12, 0, tzinfo=UTC),
        datetime(2027, 1, 3, 23, 59, tzinfo=UTC),
    ],
)
def test_hour_zero_follows_the_departure(departure):
    series = demo_fetch_hourly([(41.9, -87.6)], UNTIL, departure).series[0]
    first_hour = departure.replace(minute=0, second=0, microsecond=0)
    assert series.times[0] == first_hour.timestamp()
    assert len(series.times) == 80
    assert all(b - a == 3600 for a, b in zip(series.times, series.times[1:], strict=False))


def test_the_weather_does_not_depend_on_the_departure_date():
    later = DEPARTURE + timedelta(days=9)
    a = demo_fetch_hourly([(41.9, -87.6)], UNTIL, DEPARTURE).series[0]
    b = demo_fetch_hourly([(41.9, -87.6)], UNTIL, later).series[0]
    assert (a.gust_mph, a.snow_in) == (b.gust_mph, b.snow_in)


def test_each_cell_keeps_its_real_time_zone():
    chicago, denver = demo_fetch_hourly([(41.9, -87.6), (39.7, -105.0)], UNTIL, DEPARTURE).series
    assert chicago.tz == "America/Chicago"
    assert denver.tz == "America/Denver"


def test_a_naive_departure_is_rejected():
    with pytest.raises(ValueError):
        demo_fetch_hourly([(41.9, -87.6)], UNTIL, datetime(2026, 12, 15, 12))


def test_the_recording_is_complete_and_small():
    storm = demo._storm()
    assert (demo.DATA_DIR / demo.STORM_FILE).stat().st_size < 1_500_000
    for cell in storm["cells"]:
        for key in ("gust", "wind", "rain", "snow"):
            assert len(cell[key]) == storm["hours"]
            assert all(v is not None and v >= 0 for v in cell[key])
    assert max(max(c["gust"]) for c in storm["cells"]) > 55
