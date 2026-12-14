import gzip
import json
import logging
import random
import time
from datetime import UTC, datetime, timedelta

import pytest

from routing.clients.weather_client import FetchResult, HourlySeries
from routing.services import heatmap, risk
from routing.services.demo import demo_fetch_routes
from routing.services.geo import haversine_mi

DEPARTURE = "2026-12-15T12:40:00Z"  # frame 0 is 12:00Z
FRAME0 = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
LOS_ANGELES = (34.05, -118.24)
NEW_YORK = (40.71, -74.0)


def line(start, end, points=60):
    """A straight geometry as [lon, lat] pairs."""
    return [
        [
            start[1] + (end[1] - start[1]) * i / (points - 1),
            start[0] + (end[0] - start[0]) * i / (points - 1),
        ]
        for i in range(points)
    ]


def plan(*geometries, load_lb=20_000):
    return {
        "plan_id": "11111111-1111-1111-1111-111111111111",
        "departure_utc": DEPARTURE,
        "load_lb": load_lb,
        "routes": [{"geometry": g} for g in geometries],
    }


def series(gust=10.0, rain=0.0, snow=0.0, gusts=None):
    """Hourly rows from 11:00Z; `gusts` overrides the gust per row index."""
    start = int(FRAME0.timestamp()) - 3600
    times = tuple(start + 3600 * i for i in range(60))
    gust_values = tuple(gusts) if gusts else (gust,) * len(times)
    return HourlySeries(
        times, gust_values, (5.0,) * len(times), (rain,) * len(times), (snow,) * len(times), "UTC"
    )


class FakeFetch:
    def __init__(self, make):
        self.make = make
        self.calls = []

    def __call__(self, points, until_utc):
        self.calls.append((list(points), until_utc))
        return FetchResult([self.make(i, p) for i, p in enumerate(points)], http_calls=2)


def short_plan():
    return plan(line((41.88, -87.63), (39.74, -104.99)))


def test_grid_stays_within_30_miles_of_the_route_and_covers_it():
    geometry = line((41.88, -87.63), (39.74, -104.99))
    path = [(lat, lon) for lon, lat in geometry]
    cells, spacing = heatmap.build_grid([path])
    assert spacing == 20.0
    dense = heatmap._densify(path)
    for cell in cells:
        assert min(haversine_mi(cell, p) for p in dense) <= 30.05
    assert min(haversine_mi(cells[i], path[0]) for i in range(len(cells))) < 20.0
    assert min(haversine_mi(c, path[-1]) for c in cells) < 20.0
    assert 50 < len(cells) <= heatmap.MAX_CELLS


def test_cell_cap_holds_on_a_long_route_and_the_spacing_widens():
    middle = line(LOS_ANGELES, NEW_YORK)
    north = line((LOS_ANGELES[0] + 4, LOS_ANGELES[1]), (NEW_YORK[0] + 4, NEW_YORK[1]))
    south = line((LOS_ANGELES[0] - 3, LOS_ANGELES[1]), (NEW_YORK[0] - 3, NEW_YORK[1]))
    paths = [[(lat, lon) for lon, lat in g] for g in (middle, north, south)]
    assert haversine_mi(paths[0][0], paths[0][-1]) > 2_400
    cells, spacing = heatmap.build_grid(paths)
    assert len(cells) <= heatmap.MAX_CELLS
    assert spacing > heatmap.SPACING_MI


def test_levels_are_flat_arrays_indexed_by_cell_then_hour():
    def make(i, point):
        return series(gust=float(i % 50))

    result = heatmap.build_heatmap(short_plan(), FakeFetch(make))
    n = len(result["cells"]["lat"])
    assert len(result["cells"]["lon"]) == n
    assert result["hours"] == 49
    assert result["start_utc"] == "2026-12-15T12:00:00Z"
    assert result["plan_id"] == "11111111-1111-1111-1111-111111111111"
    assert "values" not in result
    assert list(result["levels"]) == ["overall", "wind", "rain", "snow"]
    for name in ("overall", "wind", "rain", "snow"):
        assert len(result["levels"][name]) == n * 49
    wind = result["levels"]["wind"]
    for cell in (0, 7, n - 1):
        expected = int(risk.wind_level(float(cell % 50), 20_000))
        assert set(wind[cell * 49 : (cell + 1) * 49]) == {expected}
    # 40 mph is High for a 20,000 lb load; cell 7 has a 7 mph gust (Low).
    assert result["levels"]["overall"][7 * 49] == 0
    assert result["levels"]["overall"][40 * 49] >= 2


def test_missing_data_is_minus_one():
    def make(i, point):
        return None if i == 1 else series(gusts=[None] * 60, rain=0.3)

    levels = heatmap.build_heatmap(short_plan(), FakeFetch(make))["levels"]
    for name in levels:
        assert set(levels[name][49:98]) == {-1}  # no forecast at all
    # A cell with data but no gust: wind is -1 on its own; rain 0.30 in/hr is High (2).
    assert set(levels["wind"][0:49]) == {-1}
    assert set(levels["rain"][0:49]) == {2}
    assert set(levels["snow"][0:49]) == {0}
    assert set(levels["overall"][0:49]) == {2}


EDGE_GUSTS = [24.9, 25.0, 34.9, 35.0, 44.9, 45.0, 54.4, 54.6, 54.9, 55.0, 80.0]
EDGE_RAIN = [0.0995, 0.09, 0.10, 0.2499, 0.25, 0.4999, 0.50, 1.0, 1.0004, 1.004, 1.01]
EDGE_SNOW = [0.4999, 0.5, 0.9999, 1.0, 1.9999, 2.0, 3.0, 3.0004, 3.01]


@pytest.mark.parametrize("load_lb", [0, 30_000, 30_001, 40_000, 40_001, 80_000])
def test_levels_match_risk_py_on_both_sides_of_every_threshold(load_lb):
    """The map must shade exactly what risk.py says, including values just off an edge."""
    cases = [(g, 0.0, 0.0) for g in EDGE_GUSTS]
    cases += [(10.0, r, 0.0) for r in EDGE_RAIN] + [(10.0, 0.0, s) for s in EDGE_SNOW]

    def make(i, point):
        gust, rain, snow = cases[i % len(cases)]
        return series(gust=gust, rain=rain, snow=snow)

    plan_ = {**short_plan(), "load_lb": load_lb}
    levels = heatmap.build_heatmap(plan_, FakeFetch(make))["levels"]
    n = len(levels["wind"]) // 49
    assert n >= len(cases)
    for i in range(len(cases)):
        gust, rain, snow = cases[i % len(cases)]
        expected = {
            "wind": int(risk.wind_level(gust, load_lb)),
            "rain": int(risk.rain_level(rain)),
            "snow": int(risk.snow_level(snow)),
        }
        expected["overall"] = max(expected.values())
        for name, level in expected.items():
            assert set(levels[name][i * 49 : (i + 1) * 49]) == {level}, (name, cases[i])
    # The cases that were mis-shaded when values were rounded for the client.
    by_case = {c: i for i, c in enumerate(cases)}
    wind_54_6 = levels["wind"][by_case[(54.6, 0.0, 0.0)] * 49]
    assert wind_54_6 == int(risk.Level.SEVERE if load_lb <= 30_000 else risk.Level.NO_TRAVEL)
    assert levels["rain"][by_case[(10.0, 1.004, 0.0)] * 49] == int(risk.Level.NO_TRAVEL)
    assert levels["rain"][by_case[(10.0, 0.0995, 0.0)] * 49] == int(risk.Level.LOW)


def test_frames_use_the_same_hour_rule_as_the_route_checkpoints():
    # Row k is 11:00Z + k hours and carries gust 100 + k, so a frame shows which row it used.
    rows = [10.0 + k for k in range(60)]

    def make(i, point):
        return series(gusts=rows)

    fake = FakeFetch(make)
    result = heatmap.build_heatmap(short_plan(), fake)
    wind = result["levels"]["wind"][:49]
    # Row k has a gust of 10 + k mph: frame t (12:00Z + t h) must use row t + 1, the first row at
    # or after it. That makes frame 0 an 11 mph gust and frame 48 a 59 mph gust.
    assert wind == [int(risk.wind_level(11.0 + t, 20_000)) for t in range(49)]
    assert wind[0] == 0
    assert wind[48] == int(risk.Level.NO_TRAVEL)
    assert fake.calls[0][1] == FRAME0 + timedelta(hours=48)


def test_one_weather_request_and_a_log_line(caplog):
    fake = FakeFetch(lambda i, p: series())
    with caplog.at_level(logging.INFO, logger="routing.services.heatmap"):
        result = heatmap.build_heatmap(short_plan(), fake)
    assert len(fake.calls) == 1
    assert len(fake.calls[0][0]) == len(result["cells"]["lat"])
    message = caplog.records[-1].getMessage()
    assert f"cells={len(result['cells']['lat'])}" in message
    assert "weather_http_calls=2" in message
    assert "weather_locations=" in message
    assert "weather_ms=" in message
    assert "elapsed_ms=" in message


def test_payload_for_a_full_grid_is_under_500_kb_gzipped():
    middle = line(LOS_ANGELES, NEW_YORK)
    north = line((LOS_ANGELES[0] + 4, LOS_ANGELES[1]), (NEW_YORK[0] + 4, NEW_YORK[1]))
    south = line((LOS_ANGELES[0] - 3, LOS_ANGELES[1]), (NEW_YORK[0] - 3, NEW_YORK[1]))
    rng = random.Random(1)

    def make(i, point):
        # Noisy values compress worse than real forecasts do.
        gusts = [rng.uniform(0, 60) for _ in range(60)]
        return series(gusts=gusts, rain=rng.uniform(0, 1.2), snow=rng.uniform(0, 3.5))

    result = heatmap.build_heatmap(plan(middle, north, south), FakeFetch(make))
    assert 150 < len(result["cells"]["lat"]) <= heatmap.MAX_CELLS
    packed = gzip.compress(json.dumps(result).encode())
    assert len(packed) < 500 * 1024


def test_the_cell_cap_is_250():
    assert heatmap.MAX_CELLS == 250


def test_a_heatmap_is_partial_only_when_the_forecast_fetch_was_incomplete():
    def fetch(points, until_utc):
        return FetchResult(
            [None] * len(points), http_calls=1, locations=len(points), incomplete=True
        )

    result = heatmap.build_heatmap(short_plan(), fetch)
    assert result["partial"] is True
    assert set(result["levels"]["overall"]) == {-1}
    whole = heatmap.build_heatmap(short_plan(), FakeFetch(lambda i, p: series()))
    assert whole["partial"] is False


def test_a_demo_plan_uses_the_recorded_storm_not_the_live_forecast(monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("a demo heatmap must not call the weather service")

    monkeypatch.setattr(heatmap.weather_client, "fetch_hourly", no_network)
    route = demo_fetch_routes(None, None, 0, FRAME0)[0]
    geometry = [[lon, lat] for lat, lon in route.points[::40]]
    demo_plan = {**plan(geometry), "demo": True, "load_lb": 35_000}
    result = heatmap.build_heatmap(demo_plan)
    assert result["start_utc"] == "2026-12-15T12:00:00Z"
    overall = result["levels"]["overall"]
    assert -1 not in overall
    assert max(overall) >= 3  # Severe or worse somewhere in the storm
    assert max(result["levels"]["snow"]) >= 1


def test_grid_for_three_long_routes_is_built_in_one_quick_pass():
    paths = [
        [(lat + shift, lon) for lon, lat in line(LOS_ANGELES, NEW_YORK, points=600)]
        for shift in (0, 4, -3)
    ]
    started = time.perf_counter()
    cells, _ = heatmap.build_grid(paths)
    assert time.perf_counter() - started < 1.5  # about 0.1 s here
    assert len(cells) <= heatmap.MAX_CELLS
