import math
from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from routing.services.eta import TimeAnchor, checkpoint_etas, eta_seconds, mile_at_seconds

ANCHORS = [TimeAnchor(0, 0), TimeAnchor(100, 3600), TimeAnchor(200, 10800)]
DEPARTURE = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


def test_e01_midpoint_of_a_segment():
    assert eta_seconds(ANCHORS, 50) == 1800
    assert eta_seconds(ANCHORS, 150) == 7200  # the second segment is slower


def test_e02_exactly_on_an_anchor():
    assert eta_seconds(ANCHORS, 0) == 0
    assert eta_seconds(ANCHORS, 100) == 3600
    assert eta_seconds(ANCHORS, 200) == 10800


def test_e03_repeated_anchor_mile_gives_the_earliest_time():
    stop = [TimeAnchor(0, 0), TimeAnchor(100, 3600), TimeAnchor(100, 5400), TimeAnchor(200, 9000)]
    assert eta_seconds(stop, 100) == 3600
    assert eta_seconds(stop, 150) == 7200


def test_e04_last_segment_has_zero_length():
    anchors = [TimeAnchor(0, 0), TimeAnchor(100, 3600), TimeAnchor(100, 4000)]
    assert eta_seconds(anchors, 100) == 3600
    assert eta_seconds(anchors, 100.01) == 3600
    assert eta_seconds(anchors, 50) == 1800


def test_e05_clamp_at_one_hundredth_of_a_mile_and_error_beyond():
    assert eta_seconds(ANCHORS, 200.01) == 10800
    with pytest.raises(ValueError):
        eta_seconds(ANCHORS, 200.02)


@pytest.mark.parametrize(
    "departure",
    [
        pytest.param(datetime(2026, 12, 15, 12, 0), id="E-06-naive"),
        pytest.param(
            datetime(2026, 12, 15, 12, 0, tzinfo=timezone(timedelta(hours=-5))), id="E-06-est"
        ),
    ],
)
def test_e06_departure_must_be_aware_utc(departure):
    with pytest.raises(ValueError):
        checkpoint_etas(departure, ANCHORS, [0])


def test_e07_dst_change_does_not_shift_utc_times():
    departure = datetime(2026, 3, 8, 6, 0, tzinfo=UTC)  # US clocks spring forward on this day
    anchors = [TimeAnchor(0, 0), TimeAnchor(600, 10 * 3600)]
    etas = checkpoint_etas(departure, anchors, [0, 300, 600])
    assert etas == [
        datetime(2026, 3, 8, 6, 0, tzinfo=UTC),
        datetime(2026, 3, 8, 11, 0, tzinfo=UTC),
        datetime(2026, 3, 8, 16, 0, tzinfo=UTC),
    ]
    assert all(eta.utcoffset() == timedelta(0) for eta in etas)


def test_e06_zero_offset_zone_is_converted_to_utc():
    london = datetime(
        2026, 3, 29, 0, 30, tzinfo=ZoneInfo("Europe/London")
    )  # GMT; BST starts 01:00Z
    assert london.utcoffset() == timedelta(0)
    anchors = [TimeAnchor(0, 0), TimeAnchor(100, 2 * 3600)]
    (eta,) = checkpoint_etas(london, anchors, [100])
    assert eta == datetime(2026, 3, 29, 2, 30, tzinfo=UTC)
    assert eta.tzinfo is UTC


def test_checkpoint_etas_end_to_end():
    etas = checkpoint_etas(DEPARTURE, ANCHORS, [0, 50, 200])
    assert etas == [DEPARTURE, DEPARTURE + timedelta(minutes=30), DEPARTURE + timedelta(hours=3)]


@pytest.mark.parametrize(
    "anchors",
    [
        pytest.param([TimeAnchor(0, 0)], id="E-08-one-anchor"),
        pytest.param([], id="E-08-no-anchors"),
        pytest.param([TimeAnchor(1, 0), TimeAnchor(100, 10)], id="E-08-start-mile"),
        pytest.param([TimeAnchor(0, 5), TimeAnchor(100, 10)], id="E-08-start-seconds"),
        pytest.param(
            [TimeAnchor(0, 0), TimeAnchor(50, 10), TimeAnchor(40, 20)], id="E-08-mile-down"
        ),
        pytest.param(
            [TimeAnchor(0, 0), TimeAnchor(50, 10), TimeAnchor(60, 5)], id="E-08-seconds-down"
        ),
        pytest.param([TimeAnchor(0, 0), TimeAnchor(math.nan, 10)], id="E-08-nan-mile"),
        pytest.param([TimeAnchor(0, 0), TimeAnchor(10, math.inf)], id="E-08-inf-seconds"),
    ],
)
def test_e08_invalid_anchors_raise(anchors):
    with pytest.raises(ValueError):
        eta_seconds(anchors, 5)
    with pytest.raises(ValueError):
        checkpoint_etas(DEPARTURE, anchors, [0])


@pytest.mark.parametrize("mile", [-0.001, math.nan, math.inf])
def test_e08_invalid_miles_raise(mile):
    with pytest.raises(ValueError):
        eta_seconds(ANCHORS, mile)


@pytest.mark.parametrize("mile", [0, 12.5, 50, 99.9, 100, 150, 200])
def test_mile_at_seconds_is_the_inverse_of_eta_seconds(mile):
    assert mile_at_seconds(ANCHORS, eta_seconds(ANCHORS, mile)) == pytest.approx(mile)


def test_mile_at_seconds_during_a_stop_stays_at_the_stop():
    stop = [TimeAnchor(0, 0), TimeAnchor(100, 3600), TimeAnchor(100, 5400), TimeAnchor(200, 9000)]
    assert mile_at_seconds(stop, 4000) == 100
    assert mile_at_seconds(stop, 5400) == 100
    assert mile_at_seconds(stop, 7200) == 150


def test_mile_at_seconds_repeated_time_gives_the_earliest_mile():
    jump = [TimeAnchor(0, 0), TimeAnchor(50, 1000), TimeAnchor(80, 1000), TimeAnchor(100, 2000)]
    assert mile_at_seconds(jump, 1000) == 50
    assert mile_at_seconds(jump, 1500) == 90


def test_mile_at_seconds_ends_and_errors():
    assert mile_at_seconds(ANCHORS, 0) == 0
    assert mile_at_seconds(ANCHORS, 10800) == 200
    for seconds in (-1, 10801, math.nan, math.inf):
        with pytest.raises(ValueError):
            mile_at_seconds(ANCHORS, seconds)
    with pytest.raises(ValueError):
        mile_at_seconds([TimeAnchor(0, 0)], 0)
