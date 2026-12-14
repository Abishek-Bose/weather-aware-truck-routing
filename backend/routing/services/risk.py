"""Weather risk classification for a truck at a route checkpoint.

Pure Python: no Django imports and no I/O. Each weather factor (wind gust, rain, snow) is
mapped to a level, and the overall level of a checkpoint is the highest level among the
factors that have data.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from enum import IntEnum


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


def _is_valid_factor(value: object) -> bool:
    """True for a real, finite number >= 0 (bools are not numbers here)."""
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= 0
    )


def _clean(value: float, name: str) -> float:
    if not _is_valid_factor(value):
        raise ValueError(f"{name} must be a finite number >= 0, got {value!r}")
    return round(value, NOISE_DECIMALS) + 0.0  # + 0.0 turns -0.0 into 0.0


def _check_load(load_lb: int) -> None:
    if not isinstance(load_lb, int) or isinstance(load_lb, bool) or load_lb < 0:
        raise ValueError(f"load_lb must be an int >= 0, got {load_lb!r}")


def wind_level(gust_mph: float, load_lb: int) -> Level:
    gust = _clean(gust_mph, "gust_mph")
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
    rounded = _clean(value, name)
    if rounded > no_travel_above:
        return Level.NO_TRAVEL
    if rounded >= severe:
        return Level.SEVERE
    if rounded >= high:
        return Level.HIGH
    if rounded >= moderate:
        return Level.MODERATE
    return Level.LOW


def rain_level(rain_in_hr: float) -> Level:
    return _precip_level(
        rain_in_hr,
        "rain_in_hr",
        RAIN_MODERATE_IN_HR,
        RAIN_HIGH_IN_HR,
        RAIN_SEVERE_IN_HR,
        RAIN_NO_TRAVEL_ABOVE_IN_HR,
    )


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


def _shown(
    value: float, base_decimals: int, level: Level, level_of: Callable[[float], Level]
) -> str:
    """Number for the reason text. Adds decimals until the shown number has the same level."""
    value = _clean(value, "value")
    for decimals in range(base_decimals, MAX_DECIMALS + 1):
        text = _format(value, decimals)
        if level_of(float(text)) == level:
            return text
    return _format(value, MAX_DECIMALS)


def _join(parts: list[str]) -> str:
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def _factor(value: float | None) -> float | None:
    """The factor value, or None when it is missing or unusable."""
    return value if _is_valid_factor(value) else None


def classify(weather: Weather | None, load_lb: int) -> CheckpointRisk:
    _check_load(load_lb)
    if weather is None:
        return CheckpointRisk(None, None, None, None, False, UNKNOWN_REASON)

    gust = _factor(weather.gust_mph)
    rain = _factor(weather.rain_in_hr)
    snow = _factor(weather.snow_in_hr)

    wind_lvl = None if gust is None else wind_level(gust, load_lb)
    rain_lvl = None if rain is None else rain_level(rain)
    snow_lvl = None if snow is None else snow_level(snow)

    present = [lvl for lvl in (wind_lvl, rain_lvl, snow_lvl) if lvl is not None]
    if not present:
        return CheckpointRisk(None, None, None, None, False, UNKNOWN_REASON)

    overall = max(present)
    phrases: list[str] = []
    if gust is not None and wind_lvl == overall:
        number = _shown(gust, GUST_DECIMALS, overall, lambda g: wind_level(g, load_lb))
        phrase = f"gust {number} mph"
        if wind_lvl >= Level.HIGH:
            phrase += f" with {load_lb:,} lb load"
        phrases.append(phrase)
    if rain is not None and rain_lvl == overall:
        phrases.append(f"rain {_shown(rain, PRECIP_DECIMALS, overall, rain_level)} in/hr")
    if snow is not None and snow_lvl == overall:
        phrases.append(f"snow {_shown(snow, PRECIP_DECIMALS, overall, snow_level)} in/hr")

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
