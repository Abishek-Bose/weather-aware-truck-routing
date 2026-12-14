import copy
import json
import os
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from django.core.cache import cache

from routing.clients import routing_client
from routing.clients.routing_client import (
    NoRouteError,
    Place,
    RoutingError,
    fetch_routes,
    geocode,
    gross_weight_kg,
)
from routing.services.eta import checkpoint_etas
from routing.services.geo import sample_checkpoints, simplify_indices

FIXTURES = Path(__file__).parent / "fixtures"
DEMO_DATA = Path(__file__).parents[1] / "demo_data"
MAIN = json.loads((DEMO_DATA / "tomtom_chicago_denver.json").read_text())
VIA = json.loads((FIXTURES / "tomtom_via_route.json").read_text())
GEOCODE = json.loads((FIXTURES / "tomtom_geocode_chicago.json").read_text())
NO_ROUTE = json.loads((FIXTURES / "tomtom_no_route.json").read_text())

REAL_KEY = os.environ.get("ROUTING_API_KEY", "")  # read before the tests replace it
TEST_KEY = "test-key-0123456789"
CHICAGO = Place("Chicago, IL", 41.8781, -87.6298)
DENVER = Place("Denver, CO", 39.7392, -104.9903)
NOW = datetime(2026, 12, 14, 9, 30, tzinfo=UTC)
LATER = NOW + timedelta(hours=20)


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    cache.clear()
    monkeypatch.setenv("ROUTING_API_KEY", TEST_KEY)
    monkeypatch.setattr(routing_client.time, "sleep", lambda _s: None)


class Server:
    """A mock TomTom: `routes` answers route requests (a callable gets the request)."""

    def __init__(self, handler):
        self.requests: list[httpx.Request] = []
        self._handler = handler
        self.client = httpx.Client(transport=httpx.MockTransport(self._handle))

    def _handle(self, request):
        self.requests.append(request)
        return self._handler(request)


def json_response(body, status=200):
    return httpx.Response(status, json=body)


def routes_body(*routes):
    return {"formatVersion": "0.0.12", "routes": list(routes)}


def shifted(route, dlat=0.0, dlon=0.0):
    out = copy.deepcopy(route)
    for leg in out["legs"]:
        leg["points"] = [
            {"latitude": p["latitude"] + dlat, "longitude": p["longitude"] + dlon}
            for p in leg["points"]
        ]
    return out


def go(server, load_lb=20_000, departure=LATER):
    return fetch_routes(CHICAGO, DENVER, load_lb, departure, client=server.client, now_utc=NOW)


def is_via_request(request):
    return request.url.path.count(":") == 2


# G-01, G-02: gross weight


@pytest.mark.parametrize(
    ("load_lb", "kg"),
    [
        pytest.param(20_000, 24_948, id="G-01"),
        pytest.param(50_000, 36_287, id="G-02"),
        pytest.param(0, 15_876, id="empty"),
        pytest.param(80_000, 36_287, id="capped"),
    ],
)
def test_gross_weight_kg(load_lb, kg):
    assert gross_weight_kg(load_lb) == kg


# Routes


def test_three_routes_from_the_fixture():
    server = Server(lambda _r: json_response(MAIN))
    routes = go(server)
    assert len(server.requests) == 1
    assert [round(r.distance_mi, 1) for r in routes] == [1005.6, 1166.5, 1338.3]
    assert [r.duration_s for r in routes] == [56163, 65870, 75948]
    assert routes[0].points[0] == (41.8781, -87.62978)
    assert len(routes[0].points) == 1397


def test_request_carries_truck_parameters():
    server = Server(lambda _r: json_response(MAIN))
    go(server, load_lb=50_000)
    request = server.requests[0]
    params = request.url.params
    assert request.url.path.endswith("/41.87810,-87.62980:39.73920,-104.99030/json")
    assert params["travelMode"] == "truck"
    assert params["vehicleWeight"] == "36287"
    assert params["vehicleCommercial"] == "true"
    assert params["vehicleMaxSpeed"] == "105"
    assert "avoid" not in params
    assert params["maxAlternatives"] == "2"
    assert params["instructionsType"] == "coded"
    assert params["key"] == TEST_KEY


def test_anchors_match_recorded_instructions_and_feed_eta():
    server = Server(lambda _r: json_response(MAIN))
    for raw, route in zip(MAIN["routes"], go(server), strict=True):
        anchors = route.anchors
        instructions = raw["guidance"]["instructions"]
        assert len(anchors) == len(instructions) + 2
        assert (anchors[0].mile, anchors[0].seconds) == (0.0, 0.0)
        assert (anchors[-1].mile, anchors[-1].seconds) == (route.distance_mi, route.duration_s)
        assert anchors[1].mile == pytest.approx(instructions[0]["routeOffsetInMeters"] / 1609.344)
        assert anchors[1].seconds == instructions[0]["travelTimeInSeconds"]
        assert all(
            a.mile <= b.mile and a.seconds <= b.seconds
            for a, b in zip(anchors, anchors[1:], strict=False)
        )
        checkpoints = sample_checkpoints(route.points, 25, total_mi=route.distance_mi)
        etas = checkpoint_etas(NOW, anchors, [c.mile for c in checkpoints])
        assert etas[0] == NOW
        assert etas[-1] == NOW + timedelta(seconds=route.duration_s)
        assert etas == sorted(etas)


def test_anchors_are_repaired_when_instructions_are_out_of_order():
    raw = copy.deepcopy(MAIN["routes"][0])
    raw["guidance"]["instructions"][0]["routeOffsetInMeters"] = 10**9  # past the end
    raw["guidance"]["instructions"][1]["travelTimeInSeconds"] = 0
    anchors = routing_client.parse_route(raw).anchors
    assert all(
        a.mile <= b.mile and a.seconds <= b.seconds
        for a, b in zip(anchors, anchors[1:], strict=False)
    )
    assert anchors[-1].mile == pytest.approx(raw["summary"]["lengthInMeters"] / 1609.344)


def test_via_route_keeps_cumulative_anchors_across_legs():
    server = Server(lambda _r: json_response(VIA))
    route = go(server)[0]
    assert len(VIA["routes"][0]["legs"]) == 2
    assert route.anchors[-1].seconds == route.duration_s
    assert route.points[0] == (41.8781, -87.62978)
    assert len(route.points) == sum(len(leg["points"]) for leg in VIA["routes"][0]["legs"]) - 1


# Duplicates and detours


def test_a_copy_with_a_tiny_offset_is_dropped_and_a_different_route_kept():
    r0, r1, r2 = MAIN["routes"]
    body = routes_body(r0, shifted(r0, 0.0005, 0.0005), r1, r2)
    server = Server(lambda _r: json_response(body))
    routes = go(server)
    assert [round(r.distance_mi, 1) for r in routes] == [1005.6, 1166.5, 1338.3]
    assert len(server.requests) == 1  # three distinct routes: no detour needed


def test_detours_fill_missing_routes_on_both_sides():
    only_main = routes_body(MAIN["routes"][0])
    vias = iter([VIA, routes_body(shifted(VIA["routes"][0], dlat=-2.0))])

    def handler(request):
        return json_response(next(vias) if is_via_request(request) else only_main)

    server = Server(handler)
    routes = go(server)
    assert len(routes) == 3
    assert len(server.requests) == 3
    first, second = (r.url.path.split("/")[-2].split(":")[1] for r in server.requests[1:])
    lat_a, lon_a = map(float, first.split(","))
    lat_b, lon_b = map(float, second.split(","))
    straight_lat = 41.8781 + (39.7392 - 41.8781) * (lon_a + 87.6298) / (-104.9903 + 87.6298)
    assert (lat_a - straight_lat) * (lat_b - straight_lat) < 0  # opposite sides of the line
    assert all(r.url.params["maxAlternatives"] == "0" for r in server.requests[1:])
    assert all(r.url.params["avoid"] == "borderCrossings" for r in server.requests[1:])
    assert all(r.url.params["vehicleMaxSpeed"] == "105" for r in server.requests[1:])


def test_a_failed_detour_is_skipped():
    only_main = routes_body(MAIN["routes"][0])

    def handler(request):
        if is_via_request(request):
            return json_response(NO_ROUTE["body"], 400)
        return json_response(only_main)

    routes = go(Server(handler))
    assert len(routes) == 1


def test_a_detour_that_duplicates_the_main_route_is_dropped():
    only_main = routes_body(MAIN["routes"][0])
    server = Server(lambda _r: json_response(only_main))
    assert len(go(server)) == 1
    assert len(server.requests) == 3  # the main request and both detour attempts


def longer(route, factor):
    out = copy.deepcopy(route)
    out["summary"]["lengthInMeters"] *= factor
    return out


def test_a_detour_much_longer_than_the_main_route_is_dropped():
    only_main = routes_body(MAIN["routes"][0])
    long_via = routes_body(longer(VIA["routes"][0], 1.5))  # 1.5 x 1.13 of the main route

    def handler(request):
        return json_response(long_via if is_via_request(request) else only_main)

    assert len(go(Server(handler))) == 1


def test_a_detour_just_under_the_length_limit_is_kept():
    only_main = routes_body(MAIN["routes"][0])
    ok_via = routes_body(longer(VIA["routes"][0], 1.2))  # 1.2 x 1.13 = 1.36 of the main route

    def handler(request):
        return json_response(ok_via if is_via_request(request) else only_main)

    assert len(go(Server(handler))) == 2


class Clock:
    """A fake time.monotonic that only moves when a request takes `step` seconds."""

    def __init__(self, monkeypatch):
        self.now = 0.0
        monkeypatch.setattr(routing_client.time, "monotonic", lambda: self.now)


def test_a_detour_timeout_skips_the_other_detour(monkeypatch):
    clock = Clock(monkeypatch)
    only_main = routes_body(MAIN["routes"][0])

    def handler(request):
        if not is_via_request(request):
            return json_response(only_main)
        raise httpx.ReadTimeout("slow", request=request)

    server = Server(handler)
    assert len(go(server)) == 1
    assert len(server.requests) == 3  # main, then one detour and its retry; the other is skipped
    assert clock.now == 0.0


def test_detours_share_a_total_time_budget(monkeypatch):
    clock = Clock(monkeypatch)
    only_main = routes_body(MAIN["routes"][0])
    timeouts = []

    def handler(request):
        if not is_via_request(request):
            return json_response(only_main)
        timeouts.append(request.extensions["timeout"]["read"])
        clock.now += 9.8  # the first detour takes 9.8 s of the 10 s budget
        return json_response(NO_ROUTE["body"], 400)

    server = Server(handler)
    assert len(go(server)) == 1
    assert len(server.requests) == 2  # the second detour has under 0.5 s left and is skipped
    assert timeouts == [10.0]


def test_the_detour_budget_caps_a_slow_detours_timeout(monkeypatch):
    clock = Clock(monkeypatch)
    clock.now = 0.0
    only_main = routes_body(MAIN["routes"][0])
    timeouts = []

    def handler(request):
        if not is_via_request(request):
            clock.now += 6.0  # the main request is not part of the detour budget
            return json_response(only_main)
        timeouts.append(request.extensions["timeout"]["read"])
        clock.now += 4.0
        return json_response(NO_ROUTE["body"], 400)

    go(Server(handler))
    assert timeouts == [10.0, 6.0]


# Duplicate share, by length


def line_route(points):
    """A TomTom-style route dict for a list of (lat, lon) points."""
    miles = routing_client.cumulative_miles(points)[-1]
    return {
        "summary": {"lengthInMeters": miles * 1609.344, "travelTimeInSeconds": 3600},
        "legs": [{"points": [{"latitude": a, "longitude": b} for a, b in points]}],
        "guidance": {"instructions": []},
    }


MI_LAT = 1 / 69.0934  # degrees of latitude per mile


def north(start_lat, miles, step_mi, lon=-100.0):
    count = round(miles / step_mi)
    return [(start_lat + i * step_mi * MI_LAT, lon) for i in range(count + 1)]


def east(lat, lon, miles, step_mi):
    per_mi = 1 / (69.0934 * 0.7547)  # degrees of longitude per mile at 40 N
    return [(lat, lon + i * step_mi * per_mi) for i in range(1, round(miles / step_mi) + 1)]


def share_case(shared_mi):
    """Main route: 200 mi north, dense in its first half. Branch: follows it for `shared_mi`
    in sparse 10 mi steps, then turns east for the rest of its 200 mi in 0.05 mi steps."""
    lat0 = 40.0
    main = north(lat0, 100, 0.02) + north(lat0, 200, 5.0)[21:]
    branch = north(lat0, shared_mi, 10.0)
    turn_lat = branch[-1][0]
    branch += east(turn_lat, -100.0, 200 - shared_mi, 0.05)
    return main, branch


def kept_count(main, branch):
    only = routes_body(line_route(main), line_route(branch))
    server = Server(
        lambda r: json_response(NO_ROUTE["body"], 400) if is_via_request(r) else json_response(only)
    )
    return len(go(server))


@pytest.mark.parametrize(
    ("shared_mi", "kept"),
    [
        pytest.param(179, 2, id="89.5-percent-is-distinct"),
        pytest.param(181, 1, id="90.5-percent-is-a-duplicate"),
    ],
)
def test_duplicate_share_is_measured_by_length_not_points(shared_mi, kept):
    main, branch = share_case(shared_mi)
    # Most of the branch's points are in its unshared part, so counting points would say 10%.
    assert kept_count(main, branch) == kept


@pytest.mark.parametrize(("offset_mi", "kept"), [(0.2, 1), (0.45, 2)])
def test_near_means_within_0_3_miles(offset_mi, kept):
    main = north(40.0, 100, 0.5)
    parallel = [(lat, -100.0 + offset_mi / (69.0934 * 0.7547)) for lat, _ in main]
    assert kept_count(main, parallel) == kept


def test_a_short_branch_inside_a_long_route_is_a_duplicate():
    main = north(40.0, 100, 0.5)
    assert kept_count(main, main[20:40]) == 1


# Departure


def test_a_future_departure_is_sent_as_utc_time():
    server = Server(lambda _r: json_response(MAIN))
    go(server, departure=datetime(2026, 12, 15, 8, 0, 30, tzinfo=UTC))
    assert server.requests[0].url.params["departAt"] == "2026-12-15T08:00:30Z"


@pytest.mark.parametrize("minutes_back", [0, 10])
def test_a_past_departure_sends_now(minutes_back):
    server = Server(lambda _r: json_response(MAIN))
    go(server, departure=NOW - timedelta(minutes=minutes_back))
    assert server.requests[0].url.params["departAt"] == "now"


# Errors


def test_timeouts_twice_raise_after_one_retry():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    server = Server(handler)
    with pytest.raises(RoutingError) as info:
        go(server)
    assert len(server.requests) == 2
    assert TEST_KEY not in str(info.value)


def test_server_error_then_success():
    answers = iter([httpx.Response(503), json_response(MAIN)])
    server = Server(lambda _r: next(answers))
    assert len(go(server)) == 3
    assert len(server.requests) == 2


def test_bad_request_is_a_routing_error_without_retry():
    server = Server(lambda _r: json_response({"error": "bad"}, 400))
    with pytest.raises(RoutingError) as info:
        go(server)
    assert not isinstance(info.value, NoRouteError)
    assert len(server.requests) == 1


def test_no_route_found():
    server = Server(lambda _r: json_response(NO_ROUTE["body"], NO_ROUTE["status"]))
    with pytest.raises(NoRouteError):
        go(server)


def test_empty_route_list_is_no_route():
    server = Server(lambda _r: json_response(routes_body()))
    with pytest.raises(NoRouteError):
        go(server)


def test_unexpected_response_shape():
    server = Server(lambda _r: json_response({"routes": [{"summary": {}}]}))
    with pytest.raises(RoutingError):
        go(server)


def test_missing_key_makes_no_request(monkeypatch):
    monkeypatch.delenv("ROUTING_API_KEY")
    server = Server(lambda _r: json_response(MAIN))
    with pytest.raises(RoutingError):
        go(server)
    assert server.requests == []


# Geocode


def test_geocode_maps_five_results_and_sends_filters():
    server = Server(lambda _r: json_response(GEOCODE))
    places = geocode("Chicago", client=server.client)
    assert len(places) == 5
    assert places[0] == Place("Chicago, IL", 41.883229, -87.632398)
    params = server.requests[0].url.params
    assert (params["typeahead"], params["limit"], params["countrySet"]) == ("true", "5", "US")
    assert server.requests[0].url.path.endswith("/Chicago.json")


def test_geocode_cache_hit_makes_no_call():
    server = Server(lambda _r: json_response(GEOCODE))
    first = geocode("Chicago", client=server.client)
    assert geocode("  chicago ", client=server.client) == first
    assert len(server.requests) == 1


@pytest.mark.parametrize("query", ["", "ch", "  c ", "  ab  "])
def test_short_geocode_query_makes_no_call(query):
    server = Server(lambda _r: json_response(GEOCODE))
    assert geocode(query, client=server.client) == []
    assert server.requests == []


def test_geocode_query_is_url_encoded():
    server = Server(lambda _r: json_response(GEOCODE))
    geocode("St. Louis/MO?", client=server.client)
    assert "/St.%20Louis%2FMO%3F.json" in str(server.requests[0].url)


def test_geocode_server_error_is_a_routing_error():
    server = Server(lambda _r: httpx.Response(500))
    with pytest.raises(RoutingError):
        geocode("chicago", client=server.client)
    assert len(server.requests) == 2


# Map payload size


def test_simplified_main_route_is_small_enough_for_the_map():
    route = go(Server(lambda _r: json_response(MAIN)))[0]
    kept = simplify_indices(route.points, 0.03)
    assert kept[0] == 0
    assert kept[-1] == len(route.points) - 1
    assert len(kept) <= 1500 * route.distance_mi / 1000


# Secrets


def test_fixtures_do_not_contain_the_api_key():
    for path in [*FIXTURES.glob("tomtom_*.json"), *DEMO_DATA.glob("*.json")]:
        assert not re.search(r"[?&]key=", path.read_text()), path.name


@pytest.mark.skipif(not REAL_KEY, reason="no key in the environment")
def test_the_environment_key_is_not_in_any_fixture():
    assert not any(
        REAL_KEY in p.read_text() for p in [*FIXTURES.glob("*.json"), *DEMO_DATA.glob("*.json")]
    )
