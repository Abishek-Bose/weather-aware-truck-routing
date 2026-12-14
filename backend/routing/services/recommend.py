"""Route scoring and ranking: pick the route with the least weather risk.

Pure Python: no Django imports and no I/O. Each checkpoint owns a stretch of road (the halfway
rule), so a route's risk is measured in miles per level instead of in checkpoint counts.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from routing.services.risk import Level

MILES_DECIMALS = 1  # miles are compared and shown to 0.1 mi
AVG_RISK_DECIMALS = 2  # average risk is compared and shown to 0.01
SECONDS_PER_MINUTE = 60
MINUTES_PER_HOUR = 60

MAX_UNKNOWN_SHARE = 0.10  # more unknown miles than this and the route lacks forecast data
SHARE_DECIMALS = 6
ORIGIN_TOLERANCE_MI = 0.01  # the first checkpoint must be this close to mile 0
END_TOLERANCE_MI = 0.1  # the last must be this close to the route distance...
END_TOLERANCE_SHARE = 0.01  # ...or within this share of it, whichever is larger

NO_SAFE_ROUTE_REASON = "Every route has No Travel miles"
INSUFFICIENT_FORECAST_REASON = "Not enough forecast to recommend a route"

# Ranking rules in order; the sort key holds one value per rule, then the route id.
(
    _RULE_HAS_NO_TRAVEL,
    _RULE_COVERAGE,
    _RULE_NO_TRAVEL,
    _RULE_SEVERE,
    _RULE_HIGH,
    _RULE_AVG,
    _RULE_TIME,
) = range(7)
_MILES_RULE_LEVELS = {
    _RULE_HAS_NO_TRAVEL: Level.NO_TRAVEL,
    _RULE_NO_TRAVEL: Level.NO_TRAVEL,
    _RULE_SEVERE: Level.SEVERE,
    _RULE_HIGH: Level.HIGH,
}


@dataclass(frozen=True)
class ScoredCheckpoint:
    mile: float  # distance from the origin along the route
    level: Level | None  # CheckpointRisk.overall; None = Unknown


@dataclass(frozen=True)
class RouteInput:
    route_id: str  # "A", "B", "C"
    distance_mi: float
    duration_s: int  # drive time from the routing API
    checkpoints: Sequence[ScoredCheckpoint]  # sorted by mile


@dataclass(frozen=True)
class RouteSummary:
    route_id: str
    distance_mi: float
    duration_s: int
    miles_by_level: Mapping[Level, float]  # every Level present as a key, 0.0 when none
    unknown_mi: float
    avg_risk: float | None  # None when no known miles
    worst: Level | None  # highest known level; None when all Unknown

    @property
    def no_travel_mi(self) -> float:
        return self.miles_by_level[Level.NO_TRAVEL]

    @property
    def severe_mi(self) -> float:
        return self.miles_by_level[Level.SEVERE]

    @property
    def high_mi(self) -> float:
        return self.miles_by_level[Level.HIGH]

    @property
    def has_no_travel(self) -> bool:
        return self.no_travel_mi > 0

    @property
    def covered_mi(self) -> float:
        """All miles owned by checkpoints, with or without a forecast."""
        return sum(self.miles_by_level.values()) + self.unknown_mi

    @property
    def unknown_share(self) -> float:
        """Share of the route's miles without a forecast (1.0 when it has no miles at all)."""
        covered = self.covered_mi
        return self.unknown_mi / covered if covered > 0 else 1.0

    @property
    def coverage(self) -> float:
        """Share of the route's miles that have a forecast."""
        return 1 - self.unknown_share

    @property
    def incomplete(self) -> bool:
        """True when too many miles have no forecast to trust the risk figures."""
        return round(self.unknown_share, SHARE_DECIMALS) > MAX_UNKNOWN_SHARE


@dataclass(frozen=True)
class Recommendation:
    ranked: list[RouteSummary]  # every route, best first
    recommended_id: str | None  # None when no route can be recommended
    no_safe_route: bool
    insufficient_forecast: bool  # the best route lacks forecast for too many miles
    reason: str


def checkpoint_miles(miles: Sequence[float]) -> list[float]:
    """Miles of road owned by each checkpoint: halfway back to halfway on."""
    if len(miles) < 2:
        raise ValueError("at least 2 checkpoints are needed")
    if not all(math.isfinite(m) for m in miles):
        raise ValueError("checkpoint miles must be finite")
    gaps = [b - a for a, b in zip(miles, miles[1:], strict=False)]
    if any(gap < 0 for gap in gaps):
        raise ValueError("checkpoint miles must not decrease")
    before = [0.0, *gaps]
    after = [*gaps, 0.0]
    return [(b + a) / 2 for b, a in zip(before, after, strict=True)]


def summarize(route: RouteInput) -> RouteSummary:
    if not route.route_id:
        raise ValueError("route_id must not be empty")
    if not math.isfinite(route.distance_mi) or route.distance_mi <= 0:
        raise ValueError("distance_mi must be a finite number > 0")
    if (
        not isinstance(route.duration_s, int)
        or isinstance(route.duration_s, bool)
        or route.duration_s < 0
    ):
        raise ValueError("duration_s must be an int >= 0")
    miles = [c.mile for c in route.checkpoints]
    owned = checkpoint_miles(miles)
    end_tolerance = max(END_TOLERANCE_MI, END_TOLERANCE_SHARE * route.distance_mi)
    if abs(miles[0]) > ORIGIN_TOLERANCE_MI:
        raise ValueError("the first checkpoint must be at the origin")
    if miles[-1] <= miles[0]:
        raise ValueError("the last checkpoint must be beyond the first")
    if abs(miles[-1] - route.distance_mi) > end_tolerance:
        raise ValueError("the last checkpoint must be at the end of the route")

    miles_by_level = dict.fromkeys(Level, 0.0)
    unknown_mi = 0.0
    for checkpoint, miles in zip(route.checkpoints, owned, strict=True):
        if checkpoint.level is None:
            unknown_mi += miles
        else:
            miles_by_level[checkpoint.level] += miles

    known_mi = sum(miles_by_level.values())
    avg_risk = (
        sum(int(level) * miles for level, miles in miles_by_level.items()) / known_mi
        if known_mi > 0
        else None
    )
    known_levels = [level for level, miles in miles_by_level.items() if miles > 0]
    worst = max(known_levels) if known_levels else None
    return RouteSummary(
        route_id=route.route_id,
        distance_mi=route.distance_mi,
        duration_s=route.duration_s,
        miles_by_level=miles_by_level,
        unknown_mi=unknown_mi,
        avg_risk=avg_risk,
        worst=worst,
    )


def _rule_keys(summary: RouteSummary) -> tuple:
    """Comparison values for the ranking rules, in order. Rounded only here."""
    avg = summary.avg_risk
    avg_key = (1, 0.0) if avg is None else (0, round(avg, AVG_RISK_DECIMALS))  # None sorts last
    return (
        summary.has_no_travel,
        summary.incomplete,
        round(summary.no_travel_mi, MILES_DECIMALS),
        round(summary.severe_mi, MILES_DECIMALS),
        round(summary.high_mi, MILES_DECIMALS),
        avg_key,
        summary.duration_s,
    )


def _sort_key(summary: RouteSummary) -> tuple:
    return (*_rule_keys(summary), summary.route_id)


def _miles_text(miles: float) -> str:
    rounded = round(miles, MILES_DECIMALS)
    if rounded == 0 and miles > 0:
        return f"<0.{'0' * (MILES_DECIMALS - 1)}1"
    return f"{rounded:.{MILES_DECIMALS}f}".removesuffix(".0")


def _coverage_text(summary: RouteSummary) -> str:
    return f"{math.floor(round(summary.coverage * 100, SHARE_DECIMALS))}%"


def _avg_text(avg: float | None) -> str:
    return "no forecast" if avg is None else f"{avg:.{AVG_RISK_DECIMALS}f}"


def _duration_text(minutes: int) -> str:
    hours, rest = divmod(minutes, MINUTES_PER_HOUR)
    if hours == 0:
        return f"{rest} min"
    return f"{hours} h" if rest == 0 else f"{hours} h {rest:02d} min"


def _minutes_between(a: RouteSummary, b: RouteSummary) -> int:
    """Whole minutes between two drive times, halves rounded up."""
    seconds = abs(a.duration_s - b.duration_s) + SECONDS_PER_MINUTE // 2
    return int(seconds // SECONDS_PER_MINUTE)


def _time_suffix(best: RouteSummary, other: RouteSummary) -> str:
    minutes = _minutes_between(best, other)
    if minutes == 0:
        return ", same drive time"
    comparison = "longer" if best.duration_s > other.duration_s else "shorter"
    return f", {_duration_text(minutes)} {comparison}"


def _with_unknown_note(reason: str, best: RouteSummary) -> str:
    """Add the recommended route's unknown miles to the reason when they matter."""
    if round(best.unknown_mi, MILES_DECIMALS) > 0:
        return f"{reason} ({_miles_text(best.unknown_mi)} mi without forecast)"
    return reason


def _reason(best: RouteSummary, other: RouteSummary) -> str:
    """Why `best` beats the runner-up `other`: the first ranking rule where they differ."""
    best_keys, other_keys = _rule_keys(best), _rule_keys(other)
    rule = next((r for r in range(_RULE_TIME + 1) if best_keys[r] != other_keys[r]), None)
    if rule == _RULE_TIME and _minutes_between(best, other) == 0:
        rule = None  # the drive times differ by under 30 s: treat as the same
    if rule is None:
        return f"Route {best.route_id}: same risk and drive time as Route {other.route_id}"
    if rule == _RULE_TIME:
        minutes = _duration_text(_minutes_between(best, other))
        return f"Route {best.route_id}: same risk as Route {other.route_id}, {minutes} shorter"
    if rule == _RULE_COVERAGE:
        detail = (
            f"forecast for {_coverage_text(best)} of the route vs {_coverage_text(other)}"
            f" on Route {other.route_id}"
        )
    elif rule == _RULE_AVG:
        detail = (
            f"average risk {_avg_text(best.avg_risk)} vs {_avg_text(other.avg_risk)}"
            f" on Route {other.route_id}"
        )
    else:
        level = _MILES_RULE_LEVELS[rule]
        detail = (
            f"{_miles_text(best.miles_by_level[level])} {level.label} mi vs "
            f"{_miles_text(other.miles_by_level[level])} on Route {other.route_id}"
        )
    return f"Route {best.route_id}: {detail}{_time_suffix(best, other)}"


def rank(summaries: Sequence[RouteSummary]) -> Recommendation:
    if not summaries:
        raise ValueError("at least one route is needed")
    ids = [s.route_id for s in summaries]
    if len(set(ids)) != len(ids):
        raise ValueError("route_id values must be unique")

    ranked = sorted(summaries, key=_sort_key)
    best = ranked[0]
    if all(s.has_no_travel for s in ranked):
        return Recommendation(ranked, None, True, False, NO_SAFE_ROUTE_REASON)
    if best.incomplete:
        return Recommendation(ranked, None, False, True, INSUFFICIENT_FORECAST_REASON)
    reason = (
        f"Route {best.route_id}: only route found" if len(ranked) == 1 else _reason(best, ranked[1])
    )
    return Recommendation(ranked, best.route_id, False, False, _with_unknown_note(reason, best))


def recommend(routes: Sequence[RouteInput]) -> Recommendation:
    return rank([summarize(route) for route in routes])
