import math
import time

import pytest

from routing.services.geo import (
    EARTH_RADIUS_MI,
    cumulative_miles,
    haversine_mi,
    sample_checkpoints,
    simplify_indices,
)

MI_PER_DEG = math.radians(1) * EARTH_RADIUS_MI  # one degree along a meridian


def meridian(miles: float, count: int = 2) -> list[tuple[float, float]]:
    """Points evenly spaced on a meridian from the equator, `miles` long in total."""
    return [(i * miles / MI_PER_DEG / (count - 1), 0.0) for i in range(count)]


def test_h01_one_degree_of_latitude():
    assert haversine_mi((0, 0), (1, 0)) == pytest.approx(69.093, abs=0.01)


def test_h02_symmetric_and_zero():
    a, b = (40.7128, -74.0060), (34.0522, -118.2437)
    assert haversine_mi(a, b) == pytest.approx(haversine_mi(b, a))
    assert haversine_mi(a, a) == 0.0


def test_h03_new_york_to_los_angeles():
    d = haversine_mi((40.7128, -74.0060), (34.0522, -118.2437))
    assert d == pytest.approx(2445, rel=0.005)


def test_cumulative_miles():
    miles = cumulative_miles(meridian(30, 4))
    assert miles[0] == 0.0
    assert miles == pytest.approx([0, 10, 20, 30])


def test_g01_short_trip_has_both_ends():
    cps = sample_checkpoints(meridian(8), 25)
    assert [c.mile for c in cps] == pytest.approx([0, 8])
    assert (cps[0].lat, cps[1].lat) == (0.0, meridian(8)[1][0])


def test_g02_hundred_miles_every_25():
    cps = sample_checkpoints(meridian(100), 25)
    assert [c.mile for c in cps] == pytest.approx([0, 25, 50, 75, 100])
    assert [c.index for c in cps] == [0, 1, 2, 3, 4]
    for c in cps:
        assert c.lat == pytest.approx(c.mile / MI_PER_DEG)
        assert c.lon == 0.0


@pytest.mark.parametrize("interval", [10, 25, 50])
@pytest.mark.parametrize("total", [137.3, 61, 9.9])
def test_g03_count_formula(interval, total):
    cps = sample_checkpoints(meridian(total, 5), interval)
    assert len(cps) == math.ceil(total / interval) + 1


@pytest.mark.parametrize("total", [25, 50, 100])
def test_g04_exact_multiple_has_no_duplicate_end(total):
    cps = sample_checkpoints(meridian(total, 3), 25)
    assert len(cps) == total // 25 + 1
    assert cps[-1].mile == pytest.approx(total)
    assert cps[-2].mile < cps[-1].mile


def test_g05_long_route_is_fast():
    points = meridian(2000, 20_000)
    start = time.perf_counter()
    cps = sample_checkpoints(points, 10, total_mi=2000)
    assert time.perf_counter() - start < 0.5
    assert len(cps) == 201
    miles = [c.mile for c in cps]
    assert all(a < b for a, b in zip(miles, miles[1:], strict=False))
    assert miles[-1] == 2000


def test_g06_total_mi_scales_polyline():
    cps = sample_checkpoints(meridian(99.5), 25, total_mi=100)
    assert [c.mile for c in cps] == pytest.approx([0, 25, 50, 75, 100])
    assert cps[-1].mile == 100
    assert cps[-1].lat == meridian(99.5)[1][0]
    assert cps[2].fraction == pytest.approx(0.5)


def test_g07_repeated_points():
    one, two, three = (0.0, 0.0), (1.0, 0.0), (2.0, 0.0)
    points = [one, one, two, two, two, three, three]
    cps = sample_checkpoints(points, haversine_mi(one, two))
    assert len(cps) == 3
    assert [c.lat for c in cps][1] == pytest.approx(1.0, abs=1e-4)
    assert cps[-1].lat == 2.0


def test_e01_metric_total_has_no_stacked_end_marker():
    total = 160_935 / 1609.344  # 100.000373 mi
    cps = sample_checkpoints(meridian(total, 5), 25, total_mi=total)
    assert len(cps) == 5
    assert cps[-1].mile == total
    assert total - cps[-2].mile == pytest.approx(25, abs=0.001)


@pytest.mark.parametrize(("total", "count"), [(100.05, 5), (100.6, 6)])
def test_e02_end_gap(total, count):
    assert len(sample_checkpoints(meridian(total, 5), 25)) == count


@pytest.mark.parametrize("total", [100.5, 100.4])
def test_e04_half_mile_edge_counts_as_inside_gap(total):
    assert len(sample_checkpoints(meridian(total, 5), 25, total_mi=total)) == 5


@pytest.mark.parametrize(("total", "count"), [(10.04, 11), (10.06, 12)])
def test_e05_gap_share_of_short_interval(total, count):
    assert len(sample_checkpoints(meridian(total, 5), 1, total_mi=total)) == count


@pytest.mark.parametrize("interval", [10, 25, 50])
def test_e06_count_rule(interval):
    for i in range(1, 800):
        total = i * 0.37
        cps = sample_checkpoints(meridian(total, 5), interval, total_mi=total)
        assert len(cps) == max(2, math.ceil((total - 0.5) / interval) + 1), total


def test_e03_longitude_is_interpolated():
    points = [(30.0, -100.0), (31.0, -98.0)]
    total = cumulative_miles(points)[-1]
    cps = sample_checkpoints(points, total / 2, total_mi=total)
    assert len(cps) == 3
    assert (cps[1].lat, cps[1].lon) == pytest.approx((30.5, -99.0))
    assert cps[1].fraction == pytest.approx(0.5)


G08_POINTS = [(0.0, 0.0), (1.0, 0.0), (3.0, 0.0)]  # segments of 1 and 2 degrees


def test_g08_segment_and_fraction():
    interval = MI_PER_DEG * 0.5
    cps = sample_checkpoints(G08_POINTS, interval)
    by_mile = {round(c.mile / MI_PER_DEG, 6): c for c in cps}
    origin, mid_first, vertex, mid_second, end = (
        by_mile[0],
        by_mile[0.5],
        by_mile[1.0],
        by_mile[2.0],
        by_mile[3.0],
    )
    assert (origin.segment, origin.fraction) == (0, 0.0)
    assert (mid_first.segment, mid_first.fraction) == (0, pytest.approx(0.5))
    assert (vertex.segment, vertex.fraction) == (1, pytest.approx(0.0, abs=1e-9))
    assert (mid_second.segment, mid_second.fraction) == (1, pytest.approx(0.5))
    assert (end.segment, end.fraction) == (1, 1.0)
    assert (end.lat, end.lon) == (3.0, 0.0)


V01_CASES = [
    pytest.param([(0, 0)], 25, None, id="one-point"),
    pytest.param([], 25, None, id="no-points"),
    pytest.param([(1, 1), (1, 1)], 25, None, id="zero-length"),
    pytest.param([(0, 0), (1, 0)], 0, None, id="interval-zero"),
    pytest.param([(0, 0), (1, 0)], -5, None, id="interval-negative"),
    pytest.param([(0, 0), (1, 0)], math.inf, None, id="interval-inf"),
    pytest.param([(0, 0), (1, 0)], math.nan, None, id="interval-nan"),
    pytest.param([(0, 0), (1, 0)], 25, 0, id="total-zero"),
    pytest.param([(0, 0), (1, 0)], 25, -1, id="total-negative"),
    pytest.param([(0, 0), (1, 0)], 25, math.inf, id="total-inf"),
    pytest.param([(0, 0), (1, 0)], 25, math.nan, id="total-nan"),
    pytest.param([(0, 0), (math.nan, 0)], 25, None, id="lat-nan"),
    pytest.param([(0, 0), (1, math.inf)], 25, None, id="lon-inf"),
    pytest.param([(0, 0), (90.5, 0)], 25, None, id="lat-high"),
    pytest.param([(0, 0), (-90.5, 0)], 25, None, id="lat-low"),
    pytest.param([(0, 0), (0, 180.5)], 25, None, id="lon-high"),
    pytest.param([(0, 0), (0, -180.5)], 25, None, id="lon-low"),
]


@pytest.mark.parametrize(("points", "interval", "total"), V01_CASES)
def test_v01_invalid_input(points, interval, total):
    with pytest.raises(ValueError):
        sample_checkpoints(points, interval, total)


@pytest.mark.parametrize(
    ("total", "ok"),
    [(160_934, False), (79, False), (126, False), (80, True), (125, True)],
)
def test_v02_total_ratio(total, ok):
    points = meridian(100)
    if ok:
        assert sample_checkpoints(points, 25, total)[-1].mile == total
    else:
        with pytest.raises(ValueError):
            sample_checkpoints(points, 25, total)


def _wiggly_route(count: int = 3000) -> list[tuple[float, float]]:
    """A 200 mi eastward route with a gentle wave and small noise."""
    return [
        (40 + 0.3 * math.sin(i / 200) + 0.0004 * ((i * 7919) % 11 - 5), -100 + i * 0.001)
        for i in range(count)
    ]


def _max_deviation(original, kept) -> float:
    """Largest distance from an original point to the simplified line, in miles."""
    worst = 0.0
    j = 0
    for p in original:
        while j < len(kept) - 2 and p[1] > kept[j + 1][1]:
            j += 1
        a, b = kept[j], kept[j + 1]
        t = 0.0 if b[1] == a[1] else min(1.0, max(0.0, (p[1] - a[1]) / (b[1] - a[1])))
        on_line = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        worst = max(worst, haversine_mi(p, on_line))
    return worst


def simplify(points, tolerance_mi):
    """The points `simplify_indices` keeps."""
    return [points[i] for i in simplify_indices(points, tolerance_mi)]


def test_s01_simplify_keeps_endpoints_and_reduces():
    points = _wiggly_route()
    kept = simplify(points, 0.03)
    assert kept[0] == points[0]
    assert kept[-1] == points[-1]
    assert len(kept) < len(points) / 3
    assert all(p in set(points) for p in kept)


def test_s02_simplify_stays_within_tolerance():
    points = _wiggly_route()
    assert _max_deviation(points, simplify(points, 0.03)) <= 0.03 * 1.05


def test_s03_simplify_straight_line_and_short_input():
    line = [(40.0, -100.0 + i * 0.01) for i in range(50)]
    assert simplify(line, 0.01) == [line[0], line[-1]]
    assert simplify(line[:2], 0.01) == line[:2]
    assert simplify([], 0.01) == []


def test_s04_simplify_zero_tolerance_keeps_corners():
    corner = [(0.0, 0.0), (0.0, 1.0), (1.0, 1.0)]
    assert simplify(corner, 0) == corner


@pytest.mark.parametrize("tolerance", [-0.1, math.nan, math.inf])
def test_s05_simplify_rejects_bad_tolerance(tolerance):
    with pytest.raises(ValueError):
        simplify([(0, 0), (1, 1), (2, 0)], tolerance)


def test_s06_simplify_indices_are_fast_and_sorted_on_a_long_route():
    points = [
        (40.0 + 0.2 * math.sin(i / 90), -100.0 + i * 0.0005 + 0.0002 * (i % 7))
        for i in range(15_000)
    ]
    started = time.perf_counter()
    kept = simplify_indices(points, 0.03)
    assert time.perf_counter() - started < 3  # about 0.2 s here
    assert kept[0] == 0 and kept[-1] == len(points) - 1 and kept == sorted(set(kept))
