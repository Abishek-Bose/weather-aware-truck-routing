import pytest

from routing.services.recommend import (
    MAX_UNKNOWN_SHARE,
    Recommendation,
    RouteInput,
    RouteSummary,
    ScoredCheckpoint,
    checkpoint_miles,
    rank,
    recommend,
    summarize,
)
from routing.services.risk import Level

HOUR = 3600
L, M, H, S, N = Level.LOW, Level.MODERATE, Level.HIGH, Level.SEVERE, Level.NO_TRAVEL


def make(route_id, no_travel=0.0, severe=0.0, high=0.0, avg=1.0, seconds=5 * HOUR, unknown=0.0):
    """A 100 mi RouteSummary built from the PRD section 8 table values; `unknown` is a share."""
    unknown_mi = 100 * unknown
    miles = dict.fromkeys(Level, 0.0)
    miles[N], miles[S], miles[H] = no_travel, severe, high
    miles[L] = 100 - unknown_mi - no_travel - severe - high
    return RouteSummary(route_id, 100.0, seconds, miles, unknown_mi, avg, None)


@pytest.mark.parametrize(
    ("routes", "picked", "reason"),
    [
        pytest.param(
            [
                make("A", severe=10, avg=1.2),
                make("B", high=50, avg=1.8, seconds=6 * HOUR),
            ],
            "B",
            "Route B: 0 Severe mi vs 10 on Route A, 1 h longer",
            id="K-01",
        ),
        pytest.param(
            [make("A", high=20, avg=1.0), make("B", high=10, avg=1.1, seconds=6 * HOUR)],
            "B",
            "Route B: 10 High mi vs 20 on Route A, 1 h longer",
            id="K-02",
        ),
        pytest.param(
            [make("A", high=10, avg=1.1), make("B", high=10, avg=0.9, seconds=6 * HOUR)],
            "B",
            "Route B: average risk 0.90 vs 1.10 on Route A, 1 h longer",
            id="K-03",
        ),
        pytest.param(
            [make("A"), make("B", seconds=HOUR * 11 // 2)],
            "A",
            "Route A: same risk as Route B, 30 min shorter",
            id="K-04",
        ),
        pytest.param(
            [make("A", no_travel=5, avg=0.5), make("B", severe=30, avg=1.5, seconds=6 * HOUR)],
            "B",
            "Route B: 0 No Travel mi vs 5 on Route A, 1 h longer",
            id="K-05",
        ),
    ],
)
def test_ranking_cases(routes, picked, reason):
    result = rank(routes)
    assert result.recommended_id == picked
    assert not result.no_safe_route
    if reason:
        assert result.reason == reason


def test_k06_every_route_has_no_travel():
    result = rank([make("A", no_travel=5, seconds=6 * HOUR), make("B", no_travel=2)])
    assert result.recommended_id is None
    assert result.no_safe_route
    assert not result.insufficient_forecast
    assert result.reason == "Every route has No Travel miles"
    assert [s.route_id for s in result.ranked] == ["B", "A"]


def test_t01_severe_miles_within_rounding_tie_and_fall_to_next_rule():
    result = rank([make("A", severe=10.04), make("B", severe=10.0, high=5)])
    # severe ties at 10.0; high decides, and A has fewer High miles.
    assert result.recommended_id == "A"
    assert result.reason == "Route A: 0 High mi vs 5 on Route B, same drive time"


def test_t01_average_risk_within_rounding_ties():
    result = rank([make("A", avg=1.004), make("B", avg=1.0, seconds=4 * HOUR)])
    assert result.recommended_id == "B"
    assert result.reason == "Route B: same risk as Route A, 1 h shorter"


def test_t01_rounding_is_not_applied_to_stored_values():
    summary = make("A", severe=10.04, avg=1.004)
    result = rank([summary])
    assert result.ranked[0].severe_mi == 10.04
    assert result.ranked[0].avg_risk == 1.004


def test_t02_none_average_ranks_after_a_number():
    result = rank([make("A", avg=None), make("B", avg=3.5, seconds=6 * HOUR)])
    assert result.recommended_id == "B"
    assert result.reason == "Route B: average risk 3.50 vs no forecast on Route A, 1 h longer"


def test_t03_full_tie_uses_route_id_order():
    result = rank([make("B"), make("A")])
    assert result.recommended_id == "A"
    assert result.reason == "Route A: same risk and drive time as Route B"


def test_t04_single_route():
    result = rank([make("A")])
    assert result.recommended_id == "A"
    assert result.reason == "Route A: only route found"


def test_t05_reason_compares_best_with_runner_up():
    result = rank(
        [
            make("C", high=30, seconds=4 * HOUR),
            make("A", high=10, seconds=6 * HOUR),
            make("B", high=20, seconds=5 * HOUR),
        ]
    )
    assert [s.route_id for s in result.ranked] == ["A", "B", "C"]
    assert result.reason == "Route A: 10 High mi vs 20 on Route B, 1 h longer"


def test_m01_halfway_rule():
    assert checkpoint_miles([0, 25, 50, 60]) == [12.5, 25, 17.5, 5]


def test_m02_summarize():
    route = RouteInput(
        "A",
        60.0,
        3600,
        [
            ScoredCheckpoint(0, L),
            ScoredCheckpoint(25, S),
            ScoredCheckpoint(50, H),
            ScoredCheckpoint(60, None),
        ],
    )
    summary = summarize(route)
    assert summary.miles_by_level == {L: 12.5, M: 0.0, H: 17.5, S: 25.0, N: 0.0}
    assert summary.unknown_mi == 5
    assert summary.avg_risk == pytest.approx(2.0)
    assert summary.worst == S
    assert summary.severe_mi == 25
    assert summary.high_mi == 17.5
    assert summary.no_travel_mi == 0
    assert not summary.has_no_travel


def test_m03_all_unknown():
    route = RouteInput("A", 50.0, 3600, [ScoredCheckpoint(0, None), ScoredCheckpoint(50, None)])
    summary = summarize(route)
    assert summary.avg_risk is None
    assert summary.worst is None
    assert summary.unknown_mi == 50


@pytest.mark.parametrize(
    ("a_seconds", "b_seconds", "suffix"),
    [
        pytest.param(5 * HOUR + 38 * 60, 5 * HOUR, ", 38 min longer", id="M-04-minutes"),
        pytest.param(6 * HOUR, 5 * HOUR, ", 1 h longer", id="M-04-hours"),
        pytest.param(5 * HOUR + 65 * 60, 5 * HOUR, ", 1 h 05 min longer", id="M-04-hour-minutes"),
        pytest.param(5 * HOUR + 20, 5 * HOUR, ", same drive time", id="M-04-same"),
    ],
)
def test_m04_time_format(a_seconds, b_seconds, suffix):
    result = rank([make("A", high=0, seconds=a_seconds), make("B", high=5, seconds=b_seconds)])
    assert result.reason == f"Route A: 0 High mi vs 5 on Route B{suffix}"


def test_close_drive_times_with_equal_risk_count_as_a_full_tie():
    result = rank([make("A", seconds=5 * HOUR), make("B", seconds=5 * HOUR + 20)])
    assert result.reason == "Route A: same risk and drive time as Route B"


def _route(**overrides):
    values = {
        "route_id": "A",
        "distance_mi": 50.0,
        "duration_s": 3600,
        "checkpoints": [ScoredCheckpoint(0, L), ScoredCheckpoint(50, L)],
    }
    return RouteInput(**{**values, **overrides})


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"route_id": ""}, id="V-01-empty-id"),
        pytest.param({"distance_mi": 0}, id="V-01-distance"),
        pytest.param({"duration_s": -1}, id="V-01-duration"),
        pytest.param({"duration_s": 3600.0}, id="V-03-float-duration"),
        pytest.param({"duration_s": True}, id="V-03-bool-duration"),
        pytest.param(
            {"distance_mi": 0.05, "checkpoints": [ScoredCheckpoint(0, L), ScoredCheckpoint(0, L)]},
            id="V-03-zero-length-route",
        ),
        pytest.param({"checkpoints": [ScoredCheckpoint(0, L)]}, id="V-01-one-checkpoint"),
        pytest.param({"checkpoints": []}, id="V-01-no-checkpoints"),
        pytest.param(
            {"checkpoints": [ScoredCheckpoint(10, L), ScoredCheckpoint(5, L)]}, id="V-01-unsorted"
        ),
    ],
)
def test_v01_summarize_rejects_bad_input(overrides):
    with pytest.raises(ValueError):
        summarize(_route(**overrides))


def test_v01_rank_rejects_empty_and_duplicates():
    with pytest.raises(ValueError):
        rank([])
    with pytest.raises(ValueError):
        rank([make("A"), make("A")])


def test_recommend_end_to_end():
    risky = _route(
        route_id="A",
        duration_s=3600,
        checkpoints=[ScoredCheckpoint(0, L), ScoredCheckpoint(50, N)],
    )
    calm = _route(
        route_id="B",
        duration_s=2 * 3600,
        checkpoints=[ScoredCheckpoint(0, L), ScoredCheckpoint(50, M)],
    )
    result = recommend([risky, calm])
    assert isinstance(result, Recommendation)
    assert result.recommended_id == "B"
    assert result.reason == "Route B: 0 No Travel mi vs 25 on Route A, 1 h longer"
    assert result.ranked[0].miles_by_level[M] == 25


def test_k07_tiny_no_travel_miles_still_rank_last():
    result = rank([make("A", no_travel=0.04), make("B", severe=5)])
    assert result.recommended_id == "B"
    assert result.reason == "Route B: 0 No Travel mi vs <0.1 on Route A, same drive time"


def test_k08_unknown_forecast_loses_to_full_forecast():
    result = rank(
        [make("A", high=25), make("B", unknown=0.4)],
    )
    assert result.recommended_id == "A"
    assert not result.insufficient_forecast
    assert result.reason == (
        "Route A: forecast for 100% of the route vs 60% on Route B, same drive time"
    )


def test_k09_no_travel_and_unknown_forecast_gives_no_recommendation():
    result = rank([make("A", no_travel=25), make("B", unknown=0.4)])
    assert result.recommended_id is None
    assert result.insufficient_forecast
    assert not result.no_safe_route
    assert result.reason == "Not enough forecast to recommend a route"
    assert [s.route_id for s in result.ranked] == ["B", "A"]


def test_unknown_route_with_no_travel_rival_is_not_recommended():
    result = rank([make("A", no_travel=25), make("B", unknown=1.0, seconds=5 * HOUR + 600)])
    assert result.recommended_id is None
    assert result.insufficient_forecast


@pytest.mark.parametrize(
    ("unknown", "incomplete"),
    [
        pytest.param(0.10, False, id="coverage-10pct"),
        pytest.param(0.101, True, id="coverage-10.1pct"),
    ],
)
def test_coverage_boundary(unknown, incomplete):
    assert make("A", unknown=unknown).incomplete is incomplete


@pytest.mark.parametrize(
    ("diff_s", "suffix"),
    [
        pytest.param(29, ", same drive time", id="29s"),
        pytest.param(30, ", 1 min longer", id="30s"),
        pytest.param(90, ", 2 min longer", id="90s"),
        pytest.param(150, ", 3 min longer", id="150s"),
    ],
)
def test_time_difference_rounds_half_up(diff_s, suffix):
    result = rank([make("A", seconds=5 * HOUR + diff_s), make("B", high=5)])
    assert result.reason == f"Route A: 0 High mi vs 5 on Route B{suffix}"


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"distance_mi": float("nan")}, id="V-02-nan-distance"),
        pytest.param({"duration_s": float("nan")}, id="V-02-nan-duration"),
        pytest.param(
            {"checkpoints": [ScoredCheckpoint(0, L), ScoredCheckpoint(float("nan"), L)]},
            id="V-02-nan-mile",
        ),
        pytest.param(
            {"checkpoints": [ScoredCheckpoint(0.5, L), ScoredCheckpoint(50, L)]},
            id="V-02-start-not-at-origin",
        ),
        pytest.param(
            {"checkpoints": [ScoredCheckpoint(0, L), ScoredCheckpoint(30, L)]},
            id="V-02-ends-short",
        ),
        pytest.param(
            {"checkpoints": [ScoredCheckpoint(0, L), ScoredCheckpoint(60, L)]},
            id="V-02-ends-long",
        ),
    ],
)
def test_v02_summarize_rejects_nan_and_uncovered_routes(overrides):
    with pytest.raises(ValueError):
        summarize(_route(**overrides))


def test_v02_end_tolerance_accepts_small_gap():
    route = _route(
        distance_mi=1000.0, checkpoints=[ScoredCheckpoint(0, L), ScoredCheckpoint(992, L)]
    )
    assert summarize(route).covered_mi == 992


def test_zero_covered_miles_is_incomplete_not_a_crash():
    empty = RouteSummary("A", 1.0, 60, dict.fromkeys(Level, 0.0), 0.0, None, None)
    assert empty.incomplete
    assert empty.coverage == 0.0


def test_minutes_are_whole_numbers_in_the_reason():
    def route(route_id, seconds, level):
        checkpoints = [ScoredCheckpoint(0, level), ScoredCheckpoint(50, level)]
        return _route(route_id=route_id, duration_s=seconds, checkpoints=checkpoints)

    result = recommend([route("A", 7500, L), route("B", 3600, H)])
    assert result.reason == "Route A: 0 High mi vs 50 on Route B, 1 h 05 min longer"


def test_unknown_miles_of_the_recommended_route_are_mentioned():
    result = rank([make("A", unknown=0.1), make("B", severe=5)])
    assert result.reason == (
        "Route A: 0 Severe mi vs 5 on Route B, same drive time (10 mi without forecast)"
    )
    assert rank([make("A", unknown=0.1)]).reason == (
        "Route A: only route found (10 mi without forecast)"
    )
    assert "without forecast" not in rank([make("A"), make("B", severe=5)]).reason


def test_share_rounding_uses_a_real_float_sum():
    unknown = 0.1 + 0.2
    miles = {**dict.fromkeys(Level, 0.0), L: 2.7}
    summary = RouteSummary("A", 3.0, 60, miles, unknown, 0.0, L)
    assert summary.covered_mi == 3.0
    assert unknown / summary.covered_mi > MAX_UNKNOWN_SHARE  # raw float noise puts it above
    assert not summary.incomplete


@pytest.mark.parametrize(
    ("unknown", "text"),
    [
        pytest.param(0.71, "29%", id="coverage-29"),
        pytest.param(0.104, "89%", id="coverage-89"),
        pytest.param(0.34, "66%", id="coverage-66"),  # 1 - 0.34 is 0.6599999999999999
    ],
)
def test_coverage_percent_is_floored(unknown, text):
    result = rank([make("A", unknown=unknown), make("B", severe=1)])
    assert result.reason == (
        f"Route B: forecast for 100% of the route vs {text} on Route A, same drive time"
    )


@pytest.mark.parametrize(
    ("last_mile", "ok"),
    [
        pytest.param(495, True, id="end-1pct-short"),
        pytest.param(494.5, False, id="end-1.1pct-short"),
    ],
)
def test_end_tolerance_is_one_percent_of_distance(last_mile, ok):
    route = _route(
        distance_mi=500.0, checkpoints=[ScoredCheckpoint(0, L), ScoredCheckpoint(last_mile, L)]
    )
    if ok:
        assert summarize(route).covered_mi == last_mile
    else:
        with pytest.raises(ValueError):
            summarize(route)


def test_float_duration_in_a_hand_built_summary_still_formats():
    result = rank([make("A", seconds=7500.0), make("B", high=5, seconds=3600.0)])
    assert result.reason == "Route A: 0 High mi vs 5 on Route B, 1 h 05 min longer"


def test_tiny_unknown_miles_are_not_mentioned():
    result = rank([make("A", unknown=0.000004), make("B", severe=5)])  # 0.0004 mi unknown
    assert result.reason == "Route A: 0 Severe mi vs 5 on Route B, same drive time"


def test_no_safe_route_wins_over_unknown_forecast():
    result = rank([make("A", no_travel=1, unknown=0.05), make("B", no_travel=2)])
    assert result.reason == "Every route has No Travel miles"
    assert result.no_safe_route
