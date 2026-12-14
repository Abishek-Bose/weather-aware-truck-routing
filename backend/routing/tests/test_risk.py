import math

import pytest

from routing.services.risk import (
    UNKNOWN_LABEL,
    Level,
    Weather,
    classify,
    factor_levels,
    rain_level,
    snow_level,
    wind_level,
)

L, M, H, S, N = Level.LOW, Level.MODERATE, Level.HIGH, Level.SEVERE, Level.NO_TRAVEL

WIND_CASES = [
    pytest.param(24.9, 0, L, id="W-01a"),
    pytest.param(24.9, 80_000, L, id="W-01b"),
    pytest.param(25.0, 0, M, id="W-02"),
    pytest.param(34.9, 0, M, id="W-03"),
    pytest.param(35.0, 40_000, H, id="W-04"),
    pytest.param(35.0, 40_001, S, id="W-05"),
    pytest.param(44.9, 40_001, S, id="W-06"),
    pytest.param(45.0, 30_000, S, id="W-07"),
    pytest.param(45.0, 30_001, N, id="W-08"),
    pytest.param(54.9, 0, S, id="W-09"),
    pytest.param(55.0, 0, N, id="W-10"),
    pytest.param(44.9, 40_000, H, id="L-01"),
    pytest.param(54.9, 30_000, S, id="L-02"),
    pytest.param(34.9, 80_000, M, id="L-03"),
]


@pytest.mark.parametrize(("gust", "load", "expected"), WIND_CASES)
def test_wind_level(gust, load, expected):
    assert wind_level(gust, load) == expected


@pytest.mark.parametrize(
    ("rain", "expected"),
    [
        pytest.param(0.09, L, id="R-01"),
        pytest.param(0.10, M, id="R-02"),
        pytest.param(0.25, H, id="R-03"),
        pytest.param(0.50, S, id="R-04"),
        pytest.param(1.00, S, id="R-05"),
        pytest.param(1.01, N, id="R-06"),
    ],
)
def test_rain_level(rain, expected):
    assert rain_level(rain) == expected


@pytest.mark.parametrize(
    ("snow", "expected"),
    [
        pytest.param(0.49, L, id="S-01"),
        pytest.param(0.5, M, id="S-02"),
        pytest.param(1.0, H, id="S-03"),
        pytest.param(2.0, S, id="S-04"),
        pytest.param(3.0, S, id="S-05"),
        pytest.param(3.01, N, id="S-06"),
    ],
)
def test_snow_level(snow, expected):
    assert snow_level(snow) == expected


def test_f01_float_noise_below_edge_counts_as_the_edge():
    noisy = 0.3 - 0.2
    assert repr(noisy) == "0.09999999999999998"
    risk = classify(Weather(10, noisy, 0), 0)
    assert risk.rain == M
    assert risk.overall == M
    assert risk.reason == "Rain 0.1 in/hr: Moderate"


def test_f01_float_noise_above_edge_stays_in_lower_level():
    noisy = 1.0 + 1e-12  # 1.000000000001: noise above the No Travel edge
    assert repr(noisy) == "1.000000000001"
    assert rain_level(noisy) == S
    assert rain_level(1.00001) == N


def test_c01_gust_and_snow_combine_to_severe():
    risk = classify(Weather(30, 0, 2.5), 0)
    assert risk.overall == S
    assert risk.wind == M
    assert risk.snow == S
    assert risk.rain == L
    assert not risk.incomplete


def test_c02_no_forecast_is_unknown():
    risk = classify(None, 10_000)
    assert risk.overall is None
    assert not risk.incomplete
    assert UNKNOWN_LABEL == "Unknown"


def test_c03_missing_gust_is_incomplete():
    risk = classify(Weather(None, 0.30, 0), 0)
    assert risk.overall == H
    assert risk.wind is None
    assert risk.rain == H
    assert risk.snow == L
    assert risk.incomplete


@pytest.mark.parametrize("bad", [-0.1, math.nan, math.inf, -math.inf, True])
@pytest.mark.parametrize("func", [lambda v: wind_level(v, 0), rain_level, snow_level])
def test_v01_invalid_values_raise(func, bad):
    with pytest.raises(ValueError):
        func(bad)


@pytest.mark.parametrize("func", [wind_level, lambda g, load: classify(Weather(g, 0, 0), load)])
def test_v02_negative_load_raises(func):
    with pytest.raises(ValueError):
        func(30, -1)


def test_v03_nan_gust_counts_as_missing():
    risk = classify(Weather(math.nan, 0.30, 0), 0)
    assert risk.wind is None
    assert risk.incomplete
    assert risk.overall == H


def test_two_factors_missing_is_incomplete():
    risk = classify(Weather(None, None, 2.5), 0)
    assert risk.overall == S
    assert risk.incomplete
    assert risk.reason == "Snow 2.5 in/hr: Severe (incomplete: no gust and rain data)"


def test_all_factors_nan_is_unknown():
    risk = classify(Weather(math.nan, None, math.nan), 0)
    assert risk.overall is None
    assert not risk.incomplete


def test_sustained_wind_is_ignored():
    risk = classify(Weather(10, 0, 0, wind_mph=90), 0)
    assert risk.overall == L


@pytest.mark.parametrize(
    ("weather", "load", "overall", "incomplete", "reason"),
    [
        pytest.param(
            Weather(47, 0, 0),
            35_000,
            N,
            False,
            "Gust 47 mph with 35,000 lb load: No Travel",
            id="reason-no-travel",
        ),
        pytest.param(
            Weather(38, 0, 0),
            32_000,
            H,
            False,
            "Gust 38 mph with 32,000 lb load: High",
            id="reason-high",
        ),
        pytest.param(Weather(30, 0, 2.5), 0, S, False, "Snow 2.5 in/hr: Severe", id="reason-snow"),
        pytest.param(
            Weather(None, 0.30, 0),
            0,
            H,
            True,
            "Rain 0.3 in/hr: High (incomplete: no gust data)",
            id="reason-incomplete",
        ),
        pytest.param(
            Weather(12, 0, 0),
            20_000,
            L,
            False,
            "Gust 12 mph, rain 0 in/hr and snow 0 in/hr: Low",
            id="reason-all-low",
        ),
        pytest.param(
            None,
            5_000,
            None,
            False,
            "No forecast at this checkpoint's arrival time",
            id="reason-none",
        ),
        pytest.param(
            Weather(None, None, None),
            5_000,
            None,
            False,
            "No forecast at this checkpoint's arrival time",
            id="reason-all-none",
        ),
        pytest.param(
            Weather(34.9, 0.12, 0),
            0,
            M,
            False,
            "Gust 34.9 mph and rain 0.12 in/hr: Moderate",
            id="reason-two-factors",
        ),
    ],
)
def test_reason_strings(weather, load, overall, incomplete, reason):
    risk = classify(weather, load)
    assert risk.overall == overall
    assert risk.incomplete is incomplete
    assert risk.reason == reason


def test_level_labels_and_scores():
    assert Level.NO_TRAVEL.label == "No Travel"
    assert [lvl.label for lvl in Level] == ["Low", "Moderate", "High", "Severe", "No Travel"]
    assert [int(lvl) for lvl in Level] == [0, 1, 2, 3, 4]


@pytest.mark.parametrize(
    ("gust", "load", "expected", "reason"),
    [
        pytest.param(34.96, 0, M, "Gust 34.96 mph: Moderate", id="E-01"),
        pytest.param(24.99, 0, L, None, id="E-02a"),
        pytest.param(44.99, 40_001, S, None, id="E-02b"),
        pytest.param(54.99, 30_001, N, None, id="E-02c"),
    ],
)
def test_gust_is_not_rounded_across_band_edges(gust, load, expected, reason):
    assert wind_level(gust, load) == expected
    if reason:
        assert classify(Weather(gust, 0, 0), load).reason == reason


def test_e03_precip_is_not_rounded_across_band_edges():
    assert rain_level(1.0004) == N
    assert snow_level(3.0004) == N
    assert rain_level(0.0999) == L
    assert snow_level(0.4999) == L
    risk = classify(Weather(0, 1.0004, 0), 0)
    assert risk.rain == N
    assert risk.reason == "Rain 1.0004 in/hr: No Travel"


def test_rain_phrase_formatting():
    assert classify(Weather(0, 0.12, 0), 0).reason == "Rain 0.12 in/hr: Moderate"
    assert classify(Weather(0, 1.0, 0), 0).reason == "Rain 1 in/hr: Severe"


@pytest.mark.parametrize("load", [-1, True, 35_000.0])
def test_classify_rejects_invalid_load(load):
    with pytest.raises(ValueError):
        classify(None, load)
    with pytest.raises(ValueError):
        classify(Weather(30, 0, 0), load)


@pytest.mark.parametrize("load", [True, 35_000.0])
def test_wind_level_rejects_non_int_load(load):
    with pytest.raises(ValueError):
        wind_level(47, load)


@pytest.mark.parametrize(
    ("weather", "missing"),
    [
        pytest.param(Weather(math.inf, 0, 0), "gust", id="inf-gust"),
        pytest.param(Weather(10, -0.0004, 0), "rain", id="negative-rain"),
        pytest.param(Weather(10, 0, True), "snow", id="bool-snow"),
    ],
)
def test_bad_factor_is_missing_not_an_error(weather, missing):
    risk = classify(weather, 0)
    assert risk.incomplete
    assert risk.reason.endswith(f"(incomplete: no {missing} data)")


def test_negative_zero_prints_as_zero():
    risk = classify(Weather(-0.0, -0.0, -0.0), 0)
    assert risk.reason == "Gust 0 mph, rain 0 in/hr and snow 0 in/hr: Low"


@pytest.mark.parametrize(
    ("weather", "load", "reason"),
    [
        pytest.param(Weather(12.34, 0, 0), 0, "Gust 12.3 mph, rain", id="R1-gust-1dp"),
        pytest.param(Weather(0, 0, 1.23456), 0, "Snow 1.235 in/hr: High", id="R1-snow-3dp"),
        pytest.param(Weather(34.9567, 0, 0), 0, "Gust 34.96 mph: Moderate", id="R1-gust-2dp"),
        pytest.param(
            Weather(54.96, 0, 0), 35_000, "Gust 54.96 mph with 35,000 lb load: No Travel", id="R4"
        ),
    ],
)
def test_display_precision(weather, load, reason):
    assert classify(weather, load).reason.startswith(reason)


def test_r1_noise_above_no_travel_edge():
    assert rain_level(1.000000002) == N


def test_r3_tiny_negative_noise_is_zero():
    assert rain_level(-1e-10) == L
    assert classify(Weather(10, -1e-10, 0), 0).incomplete is False
    with pytest.raises(ValueError):
        rain_level(-1e-9)


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(lambda: wind_level(250.1, 0), id="R5-gust"),
        pytest.param(lambda: rain_level(20.1), id="R5-rain"),
        pytest.param(lambda: snow_level(20.1), id="R5-snow"),
    ],
)
def test_r5_level_functions_reject_implausible_values(call):
    with pytest.raises(ValueError):
        call()


def test_r5_classify_treats_implausible_values_as_missing():
    risk = classify(Weather(300, 25, 20.1), 0)
    assert risk.overall is None
    risk = classify(Weather(250, 20, 20), 0)
    assert risk.overall == N
    assert not risk.incomplete
    risk = classify(Weather(300, 0.3, 0), 0)
    assert risk.incomplete
    assert risk.wind is None


def test_negative_noise_edge_is_zero_for_classification_and_display():
    risk = classify(Weather(10, -5e-10, 0), 0)
    assert risk.rain == L
    assert risk.reason == "Gust 10 mph, rain 0 in/hr and snow 0 in/hr: Low"
    risk = classify(Weather(-5e-10, 0, 0), 0)
    assert risk.wind == L
    assert risk.reason == "Gust 0 mph, rain 0 in/hr and snow 0 in/hr: Low"


def test_factor_levels_match_classify_for_every_kind_of_input():
    values = [None, math.nan, math.inf, -1.0, -5e-10, 0.0, 0.07, 24.9, 25, 34.96, 35.0, 44.99]
    values += [45, 54.99, 55, 251, 3.0, 3.0004, 20.5]
    for gust in values:
        for rain in values:
            for snow in (None, 0.0, 0.5, 1.0, 2.0, 3.0004, True, 25):
                for load in (0, 30_000, 30_001, 40_001, 80_000):
                    weather = Weather(gust, rain, snow)
                    levels = factor_levels(weather, load)
                    result = classify(weather, load)
                    assert (levels.overall, levels.wind, levels.rain, levels.snow) == (
                        result.overall,
                        result.wind,
                        result.rain,
                        result.snow,
                    )
    for load in (0, 35_000):
        assert factor_levels(None, load).overall is None
    for load in (-1, True, 1.5):
        with pytest.raises(ValueError):
            factor_levels(None, load)
    with pytest.raises(ValueError):
        factor_levels(Weather(1, 1, 1), -1)


def test_cached_level_functions_do_not_mix_up_bools_and_numbers():
    assert wind_level(1, 0) == L
    with pytest.raises(ValueError):
        wind_level(True, 0)
    assert wind_level(1.0, 0) == L
    with pytest.raises(ValueError):
        wind_level(True, 0)  # the earlier numeric call must not be reused for True
