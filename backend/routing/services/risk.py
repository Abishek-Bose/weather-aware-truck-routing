"""Weather risk classification for a truck at a route checkpoint.

Pure Python: no Django imports and no I/O. Each weather factor (wind gust, rain, snow) is
mapped to a level, and the overall level of a checkpoint is the highest level among the
factors that have data.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from enum import IntEnum
from functools import lru_cache
from typing import NamedTuple


class Level(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return _LABELS[self]


_LABELS = {
    Level.LOW: "Low",
    Level.MODERATE: "Moderate",
    Level.HIGH: "High",
    Level.SEVERE: "Severe",
    Level.NO_TRAVEL: "No Travel",
}

UNKNOWN_LABEL = "Unknown"
UNKNOWN_REASON = "No forecast at this checkpoint's arrival time"

# Gust thresholds in mph. A gust at or above a threshold reaches that level.
GUST_MODERATE_MPH = 25.0
GUST_HIGH_MPH = 35.0
GUST_SEVERE_MPH = 45.0
GUST_NO_TRAVEL_MPH = 55.0

# Load thresholds in lb. Heavier loads are pushed one level up in strong gusts.
LOAD_SEVERE_IN_HIGH_GUST_LB = 40_000  # gust 35 to < 45: above this load, High becomes Severe
LOAD_NO_TRAVEL_IN_SEVERE_GUST_LB = (
    30_000  # gust 45 to < 55: above this load, Severe becomes No Travel
)

# Rain thresholds in in/hr. The lower bound is included; the top two bands use ">".
RAIN_MODERATE_IN_HR = 0.10
RAIN_HIGH_IN_HR = 0.25
RAIN_SEVERE_IN_HR = 0.50
RAIN_NO_TRAVEL_ABOVE_IN_HR = 1.00

# Snow thresholds in in/hr. The lower bound is included; the top two bands use ">".
SNOW_MODERATE_IN_HR = 0.5
SNOW_HIGH_IN_HR = 1.0
SNOW_SEVERE_IN_HR = 2.0
SNOW_NO_TRAVEL_ABOVE_IN_HR = 3.0

GUST_DECIMALS = 1
PRECIP_DECIMALS = 3
NOISE_DECIMALS = 9  # rounding that only removes float noise; never moves a band edge
MAX_DECIMALS = NOISE_DECIMALS
NEGATIVE_NOISE = 5e-10  # a value this close below zero is float noise and counts as 0

# Sanity bounds: anything above is a unit mix-up (km/h or mm) and is not trusted.
MAX_GUST_MPH = 250.0
MAX_PRECIP_IN_HR = 20.0


@dataclass(frozen=True)
class Weather:
    gust_mph: float | None
    rain_in_hr: float | None  # rain + showers, already summed by the caller
    snow_in_hr: float | None  # snowfall depth per hour
    wind_mph: float | None = None  # sustained wind: display only, never classified


@dataclass(frozen=True)
class CheckpointRisk:
    overall: Level | None  # None means Unknown
    wind: Level | None
    rain: Level | None
    snow: Level | None
    incomplete: bool  # True when one or two of the three factors are missing
    reason: str


def _is_valid_factor(value: object, maximum: float) -> bool:
    """True for a real number in [0, maximum] (bools are not numbers here)."""
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(value)
        and -NEGATIVE_NOISE <= value <= maximum
    )


def _normalise(value: float) -> float:
    """Remove float noise: round to 9 decimals, and turn tiny negatives and -0.0 into 0.0."""
    return max(0.0, round(value, NOISE_DECIMALS))  # max() returns 0.0, never -0.0


def _clean(value: float, name: str, maximum: float) -> float:
    if not _is_valid_factor(value, maximum):
        raise ValueError(f"{name} must be a number between 0 and {maximum}, got {value!r}")
    return _normalise(value)


def _check_load(load_lb: int) -> None:
    if not isinstance(load_lb, int) or isinstance(load_lb, bool) or load_lb < 0:
        raise ValueError(f"load_lb must be an int >= 0, got {load_lb!r}")


@lru_cache(maxsize=65_536, typed=True)  # pure, and forecasts repeat values a lot
def wind_level(gust_mph: float, load_lb: int) -> Level:
    gust = _clean(gust_mph, "gust_mph", MAX_GUST_MPH)
    _check_load(load_lb)
    if gust >= GUST_NO_TRAVEL_MPH:
        return Level.NO_TRAVEL
    if gust >= GUST_SEVERE_MPH:
        return Level.NO_TRAVEL if load_lb > LOAD_NO_TRAVEL_IN_SEVERE_GUST_LB else Level.SEVERE
    if gust >= GUST_HIGH_MPH:
        return Level.SEVERE if load_lb > LOAD_SEVERE_IN_HIGH_GUST_LB else Level.HIGH
    if gust >= GUST_MODERATE_MPH:
        return Level.MODERATE
    return Level.LOW


def _precip_level(
    value: float, name: str, moderate: float, high: float, severe: float, no_travel_above: float
) -> Level:
    rounded = _clean(value, name, MAX_PRECIP_IN_HR)
    if rounded > no_travel_above:
        return Level.NO_TRAVEL
    if rounded >= severe:
        return Level.SEVERE
    if rounded >= high:
        return Level.HIGH
    if rounded >= moderate:
        return Level.MODERATE
    return Level.LOW


@lru_cache(maxsize=65_536, typed=True)
def rain_level(rain_in_hr: float) -> Level:
    return _precip_level(
        rain_in_hr,
        "rain_in_hr",
        RAIN_MODERATE_IN_HR,
        RAIN_HIGH_IN_HR,
        RAIN_SEVERE_IN_HR,
        RAIN_NO_TRAVEL_ABOVE_IN_HR,
    )


@lru_cache(maxsize=65_536, typed=True)
def snow_level(snow_in_hr: float) -> Level:
    return _precip_level(
        snow_in_hr,
        "snow_in_hr",
        SNOW_MODERATE_IN_HR,
        SNOW_HIGH_IN_HR,
        SNOW_SEVERE_IN_HR,
        SNOW_NO_TRAVEL_ABOVE_IN_HR,
    )


def _format(value: float, decimals: int) -> str:
    """Format with `decimals` places, dropping trailing zeros."""
    return f"{value:.{decimals}f}".rstrip("0").rstrip(".")


def _shown(value: float, base_decimals: int, key: Callable[[float], object]) -> str:
    """Number for the reason text: adds decimals until the shown number has the value's key."""
    value = _normalise(value)
    for decimals in range(base_decimals, MAX_DECIMALS):
        text = _format(value, decimals)
        if key(float(text)) == key(value):
            return text
    return _format(value, MAX_DECIMALS)


def _gust_band(gust: float) -> int:
    """Load-free band of a gust: how many gust thresholds it has reached."""
    thresholds = (GUST_MODERATE_MPH, GUST_HIGH_MPH, GUST_SEVERE_MPH, GUST_NO_TRAVEL_MPH)
    return sum(gust >= t for t in thresholds)


def _join(parts: list[str]) -> str:
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def _factor(value: float | None, maximum: float) -> float | None:
    """The factor value, or None when it is missing or unusable."""
    return value if _is_valid_factor(value, maximum) else None


def _factors(weather: Weather) -> tuple[float | None, float | None, float | None]:
    """Gust, rain and snow, each None when missing or unusable."""
    return (
        _factor(weather.gust_mph, MAX_GUST_MPH),
        _factor(weather.rain_in_hr, MAX_PRECIP_IN_HR),
        _factor(weather.snow_in_hr, MAX_PRECIP_IN_HR),
    )


class FactorLevels(NamedTuple):
    """The level of each weather factor (None when missing) and the worst of them."""

    wind: Level | None
    rain: Level | None
    snow: Level | None

    @property
    def overall(self) -> Level | None:
        return max((lvl for lvl in self if lvl is not None), default=None)


def factor_levels(weather: Weather | None, load_lb: int) -> FactorLevels:
    """The same levels as `classify`, without building the reason text."""
    _check_load(load_lb)
    if weather is None:
        return FactorLevels(None, None, None)
    gust, rain, snow = _factors(weather)
    return FactorLevels(
        wind_level(gust, load_lb) if gust is not None else None,
        rain_level(rain) if rain is not None else None,
        snow_level(snow) if snow is not None else None,
    )


def classify(weather: Weather | None, load_lb: int) -> CheckpointRisk:
    _check_load(load_lb)
    if weather is None:
        return CheckpointRisk(None, None, None, None, False, UNKNOWN_REASON)

    gust, rain, snow = _factors(weather)

    wind_lvl = None if gust is None else wind_level(gust, load_lb)
    rain_lvl = None if rain is None else rain_level(rain)
    snow_lvl = None if snow is None else snow_level(snow)

    present = [lvl for lvl in (wind_lvl, rain_lvl, snow_lvl) if lvl is not None]
    if not present:
        return CheckpointRisk(None, None, None, None, False, UNKNOWN_REASON)

    overall = max(present)
    phrases: list[str] = []
    if gust is not None and wind_lvl == overall:
        number = _shown(gust, GUST_DECIMALS, lambda g: (wind_level(g, load_lb), _gust_band(g)))
        phrase = f"gust {number} mph"
        if overall >= Level.HIGH:  # wind_lvl equals overall here
            phrase += f" with {load_lb:,} lb load"
        phrases.append(phrase)
    if rain is not None and rain_lvl == overall:
        phrases.append(f"rain {_shown(rain, PRECIP_DECIMALS, rain_level)} in/hr")
    if snow is not None and snow_lvl == overall:
        phrases.append(f"snow {_shown(snow, PRECIP_DECIMALS, snow_level)} in/hr")

    text = _join(phrases)
    reason = f"{text[0].upper()}{text[1:]}: {overall.label}"

    missing = [
        name
        for name, lvl in (("gust", wind_lvl), ("rain", rain_lvl), ("snow", snow_lvl))
        if lvl is None
    ]
    if missing:
        reason += f" (incomplete: no {_join(missing)} data)"

    return CheckpointRisk(overall, wind_lvl, rain_lvl, snow_lvl, bool(missing), reason)
