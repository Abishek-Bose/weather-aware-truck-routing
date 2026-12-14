import copy
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from django.core.cache import cache

from routing.clients import weather_client
from routing.clients.weather_client import weather_at

FIXTURES = Path(__file__).parent / "fixtures"
INCH = json.loads((FIXTURES / "open_meteo_inch.json").read_text())
MM = json.loads((FIXTURES / "open_meteo_mm.json").read_text())

BUFFALO = (42.89, -78.88)
MINNEAPOLIS = (44.98, -93.27)
DENVER = (39.74, -104.99)
NOW = datetime(2026, 12, 14, 9, 29, tzinfo=UTC)
UNTIL = NOW + timedelta(hours=10)
SNOW_ROW = 46  # the Buffalo row with snowfall of 0.11 in (0.28 cm)


def fetch_hourly(points, until=UNTIL, client=None, now=NOW):
    return weather_client.fetch_hourly(points, until, client=client, now_utc=now)


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()


@pytest.fixture(autouse=True)
def sleeps(monkeypatch):
    """Record the retry backoff instead of waiting for it."""
    waited: list[float] = []
    monkeypatch.setattr(weather_client.time, "sleep", waited.append)
    return waited


class FakeOpenMeteo:
    """Answers like Open-Meteo from the recorded fixture, one entry per requested location."""

    def __init__(self, payload=None):
        self.payload = payload or INCH
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        lats = [float(v) for v in request.url.params["latitude"].split(",")]
        lons = [float(v) for v in request.url.params["longitude"].split(",")]
        body = [self._nearest(lat, lon) for lat, lon in zip(lats, lons, strict=True)]
        # Like the real API: location_id is the request position and is missing for the first.
        body = [self._with_id(loc, i) for i, loc in enumerate(body)]
        return httpx.Response(200, json=body)

    @staticmethod
    def _with_id(location, position):
        without = {k: v for k, v in location.items() if k != "location_id"}
        return {**without, "location_id": position} if position else without

    def _nearest(self, lat, lon):
        return min(
            self.payload, key=lambda loc: abs(loc["latitude"] - lat) + abs(loc["longitude"] - lon)
        )

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self))


def row_time(index: int) -> datetime:
    return datetime.fromtimestamp(INCH[0]["hourly"]["time"][index], UTC)


def buffalo_series(payload=None):
    fake = FakeOpenMeteo(payload)
    return fetch_hourly([BUFFALO], client=fake.client()).series[0]


def test_request_parameters():
    fake = FakeOpenMeteo()
    fetch_hourly([BUFFALO], client=fake.client())
    params = fake.requests[0].url.params
    assert params["hourly"] == "wind_speed_10m,wind_gusts_10m,rain,showers,snowfall"
    assert params["wind_speed_unit"] == "mph"
    assert params["precipitation_unit"] == "inch"
    assert params["timeformat"] == "unixtime"
    assert params["timezone"] == "auto"
    assert (
        params["forecast_hours"] == "24"
    )  # 09:00 to 19:29 is 11 h, plus the current hour and a spare, rounded up to a day
    assert params["past_hours"] == "1"
    assert "forecast_days" not in params
    assert params["latitude"] == "42.875"  # the centre of its 0.25 degree cell
    assert params["longitude"] == "-78.875"


def test_t01_eta_between_rows_takes_gust_rain_snow_from_the_next_row():
    series = buffalo_series()
    hourly = INCH[0]["hourly"]
    weather = weather_at(series, row_time(SNOW_ROW - 1) + timedelta(minutes=20))
    assert weather.gust_mph == hourly["wind_gusts_10m"][SNOW_ROW]
    assert weather.snow_in_hr == 0.11
    expected_rain = hourly["rain"][SNOW_ROW] + hourly["showers"][SNOW_ROW]
    assert weather.rain_in_hr == pytest.approx(expected_rain)


def test_t02_eta_exactly_on_a_row_takes_that_row():
    series = buffalo_series()
    hourly = INCH[0]["hourly"]
    weather = weather_at(series, row_time(SNOW_ROW))
    assert weather.snow_in_hr == hourly["snowfall"][SNOW_ROW] == 0.11
    assert weather.gust_mph == hourly["wind_gusts_10m"][SNOW_ROW]


def test_t03_sustained_wind_comes_from_the_nearest_row():
    series = buffalo_series()
    winds = INCH[0]["hourly"]["wind_speed_10m"]
    before = SNOW_ROW - 1
    assert winds[before] != winds[SNOW_ROW]
    base = row_time(before)
    assert weather_at(series, base + timedelta(minutes=20)).wind_mph == winds[before]
    assert weather_at(series, base + timedelta(minutes=30)).wind_mph == winds[before]  # tie
    assert weather_at(series, base + timedelta(minutes=31)).wind_mph == winds[SNOW_ROW]


def test_t04_eta_outside_the_forecast_is_unknown():
    series = buffalo_series()
    last = datetime.fromtimestamp(series.times[-1], UTC)
    first = datetime.fromtimestamp(series.times[0], UTC)
    assert weather_at(series, last) is not None
    assert weather_at(series, last + timedelta(seconds=1)) is None
    # Each row covers the hour before it: exactly one hour before the first row has no row.
    assert weather_at(series, first - timedelta(hours=1)) is None
    assert weather_at(series, first - timedelta(hours=1) + timedelta(seconds=1)) is not None
    assert weather_at(series, first) is not None
    assert weather_at(None, first) is None


def test_weather_at_rejects_naive_datetimes():
    with pytest.raises(ValueError):
        weather_at(buffalo_series(), datetime(2026, 12, 15, 12, 0))


def test_u01_snowfall_is_converted_by_the_inch_setting():
    snow_inch = INCH[0]["hourly"]["snowfall"]
    snow_cm = MM[0]["hourly"]["snowfall"]
    assert INCH[0]["hourly_units"]["snowfall"] == "inch"
    assert MM[0]["hourly_units"]["snowfall"] == "cm"
    assert snow_inch[SNOW_ROW] == 0.11
    assert snow_cm[SNOW_ROW] == 0.28
    assert snow_cm[SNOW_ROW] / 2.54 == pytest.approx(snow_inch[SNOW_ROW], abs=0.005)
    # So the client uses the inch value as it is, with no extra division.
    assert buffalo_series().snow_in[SNOW_ROW] == snow_inch[SNOW_ROW]


def test_rain_is_rain_plus_showers_and_none_if_either_is_missing():
    payload = copy.deepcopy(INCH)
    hourly = payload[0]["hourly"]
    hourly["rain"][10], hourly["showers"][10] = 0.1, 0.05
    hourly["rain"][11], hourly["showers"][11] = None, 0.05
    hourly["rain"][12], hourly["showers"][12] = 0.1, None
    hourly["wind_gusts_10m"][13] = None
    series = buffalo_series(payload)
    assert series.rain_in[10] == pytest.approx(0.15)
    assert series.rain_in[11] is None
    assert series.rain_in[12] is None
    assert series.gust_mph[13] is None
    weather = weather_at(series, datetime.fromtimestamp(series.times[11], UTC))
    assert weather.rain_in_hr is None


def test_timezone_is_returned_per_location_in_input_order():
    fake = FakeOpenMeteo()
    result = fetch_hourly([DENVER, BUFFALO, MINNEAPOLIS], client=fake.client())
    assert [s.tz for s in result.series] == [
        "America/Denver",
        "America/New_York",
        "America/Chicago",
    ]
    assert result.http_calls == 1


def test_a_single_location_response_object_is_accepted():
    fake = FakeOpenMeteo()
    handler = fake

    def single(request):
        response = handler(request)
        return httpx.Response(200, json=json.loads(response.content)[0])

    client = httpx.Client(transport=httpx.MockTransport(single))
    assert fetch_hourly([BUFFALO], client=client).series[0].tz == "America/New_York"


def test_second_identical_call_uses_the_cache():
    fake = FakeOpenMeteo()
    first = fetch_hourly([BUFFALO, DENVER], client=fake.client())
    second = fetch_hourly([BUFFALO, DENVER], client=fake.client())
    assert first.http_calls == 1
    assert second.http_calls == 0
    assert len(fake.requests) == 1
    assert second.series == first.series
    later = UNTIL + timedelta(hours=24)
    assert fetch_hourly([BUFFALO], later, client=fake.client()).http_calls == 1  # range in the key
    next_hour = NOW + timedelta(hours=1)
    assert fetch_hourly([BUFFALO], UNTIL, client=fake.client(), now=next_hour).http_calls == 1


def test_only_uncached_cells_are_requested():
    fake = FakeOpenMeteo()
    fetch_hourly([BUFFALO], client=fake.client())
    fetch_hourly([BUFFALO, DENVER], client=fake.client())
    assert fake.requests[1].url.params["latitude"] == "39.625"


def test_nearby_points_share_one_location():
    fake = FakeOpenMeteo()
    result = fetch_hourly([(42.89, -78.88), (42.91, -78.92)], client=fake.client())
    assert len(fake.requests[0].url.params["latitude"].split(",")) == 1
    assert result.series[0] is not None
    assert result.series[0] == result.series[1]


def test_a_500_cell_fetch_is_fully_cached_for_the_next_request():
    points = [(20 + 0.25 * i, -100.0 + 0.25 * (i % 7) * 10) for i in range(500)]
    fake = FakeOpenMeteo()
    first = fetch_hourly(points, client=fake.client())
    again = fetch_hourly(points, client=fake.client())
    assert first.http_calls == 5
    assert again.http_calls == 0
    assert len(fake.requests) == 5


def test_150_points_make_two_calls():
    points = [(30 + 0.25 * i, -100.0) for i in range(150)]
    fake = FakeOpenMeteo()
    result = fetch_hourly(points, client=fake.client())
    sizes = [len(r.url.params["latitude"].split(",")) for r in fake.requests]
    assert sizes == [100, 50]
    assert result.http_calls == 2
    assert all(s is not None for s in result.series)


def test_429_gives_unknown_without_retry():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(429)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = fetch_hourly([BUFFALO], client=client)
    assert result.series == [None]
    assert len(calls) == 1
    assert result.http_calls == 1


@pytest.mark.parametrize(
    ("response", "logged"),
    [
        (
            # Open-Meteo's own 429 body
            httpx.Response(
                429,
                json={
                    "reason": "Daily API request limit exceeded. Please try again tomorrow.",
                    "error": True,
                },
            ),
            "rate limit reached: Daily API request limit exceeded. Please try again tomorrow.",
        ),
        (httpx.Response(429, json={"reason": "x" * 500}), "rate limit reached: " + "x" * 120),
        (
            httpx.Response(429, json={"reason": "Hourly limit\nINFO fake line\r\n"}),
            "rate limit reached: Hourly limit INFO fake line",
        ),
        (httpx.Response(429, text="Too Many Requests"), "rate limit reached: no reason given"),
        (httpx.Response(429, json=["not", "an", "object"]), "rate limit reached: no reason given"),
        (httpx.Response(429, json={"error": True}), "rate limit reached: no reason given"),
    ],
    ids=["daily", "long-reason-cut", "newlines-joined", "not-json", "json-list", "no-reason"],
)
def test_a_429_logs_which_limit_was_hit(caplog, response, logged):
    client = httpx.Client(transport=httpx.MockTransport(lambda request: response))
    with caplog.at_level("WARNING", logger="routing.clients.weather_client"):
        result = fetch_hourly([BUFFALO], client=client)
    assert result.series == [None]
    assert result.rate_limited
    assert [r.getMessage() for r in caplog.records] == [f"Open-Meteo {logged}"]


def test_late_evening_request_covers_a_trip_past_local_midnight():
    # 20:20 Pacific on 14 Dec is 04:20Z on 15 Dec; a 10 h trip ends 14:20Z.
    now = datetime(2026, 12, 15, 4, 20, tzinfo=UTC)
    fake = FakeOpenMeteo()
    fetch_hourly([BUFFALO], now + timedelta(hours=10), client=fake.client(), now=now)
    params = fake.requests[0].url.params
    assert params["forecast_hours"] == "24"  # rows 04:00Z to 16:00Z, rounded up to a day
    assert "forecast_days" not in params


def test_forecast_hours_are_capped_and_never_below_one_day():
    fake = FakeOpenMeteo()
    fetch_hourly([BUFFALO], NOW + timedelta(hours=1000), client=fake.client())
    fetch_hourly([DENVER], NOW - timedelta(hours=5), client=fake.client())
    assert fake.requests[0].url.params["forecast_hours"] == "384"
    assert fake.requests[1].url.params["forecast_hours"] == "24"


@pytest.mark.parametrize(
    ("hours_ahead", "requested"),
    [(0, 24), (21, 24), (22, 24), (23, 48), (45, 48), (46, 48), (47, 72), (200, 216), (1000, 384)],
)
def test_forecast_hours_round_up_to_whole_days(hours_ahead, requested):
    """Needed rows are hours_ahead + 2: 22 hours ahead still fits a day, 23 does not."""
    fake = FakeOpenMeteo()
    fetch_hourly(
        [BUFFALO], NOW.replace(minute=0) + timedelta(hours=hours_ahead), client=fake.client()
    )
    assert fake.requests[0].url.params["forecast_hours"] == str(requested)


def test_departures_in_the_same_day_bucket_share_cache_entries():
    fake = FakeOpenMeteo()
    first = fetch_hourly([BUFFALO, DENVER], NOW + timedelta(hours=10), client=fake.client())
    same_bucket = fetch_hourly([BUFFALO, DENVER], NOW + timedelta(hours=12), client=fake.client())
    later_bucket = fetch_hourly([BUFFALO, DENVER], NOW + timedelta(hours=30), client=fake.client())
    assert first.locations == 2
    assert same_bucket.locations == 0  # moving the departure two hours re-fetches nothing
    assert later_bucket.locations == 2  # needs the 48 h range: a different key
    keys = {
        hours: weather_client._cache_key((42.875, -78.875), 0, hours)
        for hours in (
            weather_client._forecast_hours(NOW.replace(minute=0), NOW + timedelta(hours=h))
            for h in (10, 12, 30)
        )
    }
    assert len(keys) == 2


def test_503_then_200_retries_once(sleeps):
    fake = FakeOpenMeteo()
    state = {"n": 0}

    def handler(request):
        state["n"] += 1
        return httpx.Response(503) if state["n"] == 1 else fake(request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = fetch_hourly([BUFFALO], client=client)
    assert result.series[0] is not None
    assert result.http_calls == 2
    assert sleeps == [0.5]


def test_503_twice_gives_unknown():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    result = fetch_hourly([BUFFALO], client=client)
    assert result.series == [None]
    assert result.http_calls == 2


def test_timeout_twice_gives_unknown():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = fetch_hourly([BUFFALO], client=client)
    assert result.series == [None]
    assert result.http_calls == 2


@pytest.mark.parametrize(
    "response",
    [
        pytest.param(httpx.Response(200, content=b"not json"), id="bad-json"),
        pytest.param(httpx.Response(200, json=INCH[:1]), id="wrong-location-count"),
        pytest.param(httpx.Response(200, json=[{"hourly": {}}] * 2), id="missing-columns"),
        pytest.param(httpx.Response(400, json={"error": True}), id="bad-request"),
    ],
)
def test_bad_responses_give_unknown(response):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: response))
    result = fetch_hourly([BUFFALO, DENVER], client=client)
    assert result.series == [None, None]


def test_failed_cells_are_not_cached():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    fetch_hourly([BUFFALO], client=client)
    fake = FakeOpenMeteo()
    assert fetch_hourly([BUFFALO], client=fake.client()).series[0] is not None


def test_naive_until_raises():
    with pytest.raises(ValueError):
        fetch_hourly([BUFFALO], datetime(2026, 12, 14, 19, 0))


MANY_POINTS = [(30 + 0.25 * i, -100.0) for i in range(250)]  # 3 chunks: 100, 100, 50


def test_w2_429_on_the_first_chunk_skips_the_other_chunks():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(429)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = fetch_hourly(MANY_POINTS, client=client)
    assert len(calls) == 1
    assert result.http_calls == 1
    assert result.series == [None] * 250


def test_w2_timeouts_on_the_first_chunk_skip_the_other_chunks():
    calls = []

    def handler(request):
        calls.append(request)
        raise httpx.ReadTimeout("slow", request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = fetch_hourly(MANY_POINTS, client=client)
    assert len(calls) == 2
    assert result.http_calls == 2
    assert result.series == [None] * 250


def test_w2_total_budget_stops_further_chunks(monkeypatch):
    clock = {"now": 0.0}
    monkeypatch.setattr(weather_client.time, "monotonic", lambda: clock["now"])
    fake = FakeOpenMeteo()

    def handler(request):
        clock["now"] += 20  # each call takes longer than the 15 s budget
        return fake(request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = fetch_hourly(MANY_POINTS, client=client)
    assert result.http_calls == 1
    assert all(s is not None for s in result.series[:100])
    assert result.series[100:] == [None] * 150


def test_a_budget_that_runs_out_between_the_check_and_the_request_sends_nothing(monkeypatch):
    # The deadline check passes at t=0; by the time the timeout is worked out it is t=20.
    readings = iter([0.0, 0.0])  # the deadline is set, then checked
    monkeypatch.setattr(weather_client.time, "monotonic", lambda: next(readings, 20.0))
    sent = []
    client = httpx.Client(
        transport=httpx.MockTransport(lambda r: sent.append(r) or httpx.Response(200))
    )
    result = fetch_hourly([BUFFALO, DENVER], client=client)
    assert sent == []
    assert result.series == [None, None]
    assert result.http_calls == 0
    assert result.locations == 0
    assert result.incomplete
    assert not result.rate_limited


def test_w4_default_client_has_a_10_second_timeout(monkeypatch):
    seen = {}
    real_client = httpx.Client

    def spy(**kwargs):
        seen.update(kwargs)
        return real_client(transport=httpx.MockTransport(FakeOpenMeteo()))

    monkeypatch.setattr(weather_client.httpx, "Client", spy)
    fetch_hourly([BUFFALO])
    assert seen["timeout"] == 10.0


def test_w4_locations_are_matched_by_location_id_not_list_order():
    fake = FakeOpenMeteo()

    def reversed_handler(request):
        body = json.loads(fake(request).content)
        return httpx.Response(200, json=body[::-1])

    client = httpx.Client(transport=httpx.MockTransport(reversed_handler))
    result = fetch_hourly([BUFFALO, DENVER, MINNEAPOLIS], client=client)
    assert [s.tz for s in result.series] == [
        "America/New_York",
        "America/Denver",
        "America/Chicago",
    ]


def test_w4_duplicate_or_out_of_range_location_ids_give_unknown():
    bad = [dict(INCH[0], location_id=1), dict(INCH[1], location_id=1)]
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=bad)))
    assert fetch_hourly([BUFFALO, DENVER], client=client).series == [None, None]


def test_r3_cache_entry_from_the_previous_hour_is_not_reused():
    fake = FakeOpenMeteo()
    fetch_hourly([BUFFALO], client=fake.client())
    same_hour = NOW + timedelta(minutes=20)
    assert fetch_hourly([BUFFALO], client=fake.client(), now=same_hour).http_calls == 0
    next_hour = NOW + timedelta(hours=1)
    result = fetch_hourly(
        [BUFFALO], UNTIL + timedelta(hours=1), client=fake.client(), now=next_hour
    )
    assert result.http_calls == 1  # same horizon relative to the new hour, but a new key


def _timeouts_seen(monkeypatch, clock):
    """A handler that records each request's timeout and fails with a timeout."""
    monkeypatch.setattr(weather_client.time, "monotonic", lambda: clock["now"])
    seen = []

    def handler(request):
        seen.append(request.extensions["timeout"]["read"])
        clock["now"] += clock["step"]
        raise httpx.ReadTimeout("slow", request=request)

    return seen, httpx.Client(transport=httpx.MockTransport(handler))


def test_r1_each_attempt_timeout_is_capped_by_the_time_left(monkeypatch):
    clock = {"now": 0.0, "step": 5.0}
    seen, client = _timeouts_seen(monkeypatch, clock)
    fetch_hourly([BUFFALO], client=client)
    # 15 s budget: the first attempt gets 10 s; after 5 s and the 0.5 s backoff, 10 s are left.
    assert seen == [10.0, 10.0]
    clock.update(now=0.0, step=7.0)
    seen.clear()
    fetch_hourly([DENVER], client=client)
    assert seen == [10.0, 8.0]  # 7 s were used, so the retry gets the 8 s that are left


def test_r1_no_retry_when_less_than_two_seconds_remain(monkeypatch):
    clock = {"now": 0.0, "step": 14.0}
    seen, client = _timeouts_seen(monkeypatch, clock)
    result = fetch_hourly([BUFFALO], client=client)
    assert seen == [10.0]
    assert result.http_calls == 1
    assert result.series == [None]


@pytest.mark.parametrize(
    ("point", "centre"),
    [
        pytest.param((42.89, -78.88), (42.875, -78.875), id="inside"),
        pytest.param(
            (42.75, -79.0), (42.875, -78.875), id="south-west-corner-belongs-to-this-cell"
        ),
        pytest.param((42.7499, -79.0001), (42.625, -79.125), id="just-below-both-edges"),
        pytest.param((42.9999, -78.7501), (42.875, -78.875), id="just-inside-north-east"),
        pytest.param((43.0, -78.75), (43.125, -78.625), id="north-east-edge-is-the-next-cell"),
        pytest.param((0.0, 0.0), (0.125, 0.125), id="origin"),
        pytest.param((-0.01, -0.01), (-0.125, -0.125), id="negative-side-of-the-origin"),
    ],
)
def test_cell_boundaries_snap_to_the_centre_of_a_quarter_degree_cell(point, centre):
    assert weather_client._cell(point) == centre


def test_every_point_is_within_12_miles_of_its_cell_centre():
    from routing.services.geo import haversine_mi

    # A 0.01 degree grid over one cell at the southern edge of the US, where the cell is widest.
    points = [(25 + i / 100, -100 + j / 100) for i in range(26) for j in range(26)]
    worst = max(haversine_mi(p, weather_client._cell(p)) for p in points)
    assert 11 < worst < 12  # about 11.7 mi in the corners


def test_checkpoints_in_one_cell_share_one_location_and_each_gets_its_cells_series():
    near = [(42.80, -78.90), (42.76, -78.99), (42.99, -78.76)]  # one cell, centre 42.875/-78.875
    other = (42.60, -78.90)  # the cell to the south
    fake = FakeOpenMeteo()
    result = fetch_hourly([*near, other, near[0]], client=fake.client())
    assert result.locations == 2
    assert fake.requests[0].url.params["latitude"] == "42.875,42.625"
    assert fake.requests[0].url.params["longitude"] == "-78.875,-78.875"
    assert result.series[0] == result.series[1] == result.series[2] == result.series[4]
    assert result.series[3] is not None
    assert not result.incomplete
    assert not result.rate_limited


def test_a_10_mile_chicago_to_denver_trip_needs_far_fewer_locations_than_checkpoints():
    chicago, denver = (41.88, -87.63), (39.74, -104.99)
    points = [
        (
            chicago[0] + (denver[0] - chicago[0]) * i / 355,
            chicago[1] + (denver[1] - chicago[1]) * i / 355,
        )
        for i in range(356)
    ]
    fake = FakeOpenMeteo()
    result = fetch_hourly(points, client=fake.client())
    assert result.locations < 356 * 0.5
    assert result.locations == len({weather_client._cell(p) for p in points})


def test_a_429_on_chunk_2_of_3_keeps_chunk_1_and_flags_the_rest():
    fake = FakeOpenMeteo()
    answers = []

    def handler(request):
        answers.append(request)
        return fake(request) if len(answers) == 1 else httpx.Response(429)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = fetch_hourly(MANY_POINTS, client=client)
    assert len(answers) == 2  # chunk 3 is not even tried
    assert result.http_calls == 2
    assert result.locations == 200  # chunk 3 was never sent, so it is not counted
    assert result.rate_limited
    assert result.incomplete
    assert all(s is not None for s in result.series[:100])
    assert result.series[100:] == [None] * 150
    # A retry asks only for what is missing.
    retry = FakeOpenMeteo()
    again = fetch_hourly(MANY_POINTS, client=retry.client())
    assert again.locations == 150
    assert not again.incomplete
    assert not again.rate_limited


def test_a_server_error_is_incomplete_but_not_rate_limited():
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(503)))
    result = fetch_hourly([BUFFALO], client=client)
    assert result.series == [None]
    assert result.incomplete
    assert not result.rate_limited
