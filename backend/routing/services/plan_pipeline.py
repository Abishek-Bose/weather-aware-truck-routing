"""Builds a weather-aware plan: routes, checkpoints, ETAs, weather, risk and the recommendation.

The external calls (routing, weather, geometry simplification) are injected so the pipeline can
be tested without the network. The response matches the frontend `PlanResponse` type.
"""

import logging
import time
import uuid
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from django.core.cache import cache

from routing.clients import weather_client
from routing.models import PlanSnapshot
from routing.services import eta, geo, heatmap, recommend, risk

if TYPE_CHECKING:
    from routing.clients.routing_client import Place, RawRoute

logger = logging.getLogger(__name__)

ROUTE_LABELS = "ABC"
ROUTE_CACHE_SECONDS = 60 * 60
SIMPLIFY_TOLERANCE_MI = 0.03
SECONDS_PER_HOUR = 3600
UNKNOWN_LABEL = risk.UNKNOWN_LABEL
SimplifyIndices = Callable[[Sequence[geo.LatLon], float], list[int]]

MILES_DECIMALS = 1
AVG_RISK_DECIMALS = 2
COVERAGE_DECIMALS = 3
COORD_DECIMALS = 5
SPEED_DECIMALS = 1  # mph
RATE_DECIMALS = 2  # in/hr
PLACE_KEY_DECIMALS = 4


@dataclass(frozen=True)
class PlanInput:
    origin: "Place"
    destination: "Place"
    departure_utc: datetime  # aware UTC
    load_lb: int
    interval_mi: int


def _point_at(points: Sequence[geo.LatLon], miles: Sequence[float], mile: float) -> geo.LatLon:
    """The point `mile` miles along the polyline, interpolated between its vertices."""
    if mile <= 0:
        return points[0]
    if mile >= miles[-1]:
        return points[-1]
    i = bisect_right(miles, mile) - 1
    fraction = (mile - miles[i]) / (miles[i + 1] - miles[i])
    lat = points[i][0] + fraction * (points[i + 1][0] - points[i][0])
    lon = points[i][1] + fraction * (points[i + 1][1] - points[i][1])
    return (lat, lon)


def _level_runs(scored: Sequence[recommend.ScoredCheckpoint]) -> list[tuple[float, float, str]]:
    """(start mile, end mile, level) per run of checkpoints with the same level.

    A checkpoint owns the road from halfway back to halfway on, the same rule as
    `recommend.checkpoint_miles`. Neighbours with the same level are merged.
    """
    miles = [c.mile for c in scored]
    bounds = [miles[0]] + [(a + b) / 2 for a, b in zip(miles, miles[1:], strict=False)]
    bounds.append(miles[-1])
    runs: list[tuple[float, float, str]] = []
    for checkpoint, start, end in zip(scored, bounds, bounds[1:], strict=False):
        label = _label(checkpoint.level)
        if end <= start:
            continue
        if runs and runs[-1][2] == label:
            runs[-1] = (runs[-1][0], end, label)
        else:
            runs.append((start, end, label))
    return runs


def _truck_track(work: "_RouteWork", departure_utc: datetime) -> list[list[float] | None]:
    """[lon, lat] of the truck at each heatmap frame, or None once it has arrived."""
    frame0 = heatmap.frame_start(departure_utc)
    track: list[list[float] | None] = []
    for hour in range(heatmap.HOURS):
        elapsed = (frame0 + timedelta(hours=hour) - departure_utc).total_seconds()
        if elapsed > work.route.duration_s:
            track.append(None)
            continue
        # Before departure the truck waits at the origin.
        mile = eta.mile_at_seconds(work.route.anchors, max(elapsed, 0.0))
        track.append(_lon_lat([_point_at(work.line_points, work.line_miles, mile)])[0])
    return track


def _stretches(work: "_RouteWork", scored: Sequence[recommend.ScoredCheckpoint]) -> list[dict]:
    """The route cut into runs of one level. Neighbouring stretches share their end point."""
    points, miles = work.line_points, work.line_miles
    runs = _level_runs(scored)
    cuts = [_point_at(points, miles, start) for start, _, _ in runs]
    cuts.append(_point_at(points, miles, runs[-1][1]))
    stretches = []
    for (start, end, label), first, last in zip(runs, cuts, cuts[1:], strict=False):
        inside = points[bisect_right(miles, start) : bisect_left(miles, end)]
        stretches.append({"level": label, "path": _lon_lat([first, *inside, last])})
    return stretches


def _lon_lat(points: Sequence[geo.LatLon]) -> list[list[float]]:
    return [[round(lon, COORD_DECIMALS), round(lat, COORD_DECIMALS)] for lat, lon in points]


@dataclass(frozen=True)
class _RouteWork:
    """One route with its sampled checkpoints, their arrival times and its drawn line.

    The line is the route simplified once. Its miles are the dense geometry's miles at the kept
    points, scaled to the routing API's distance, so they match the checkpoint miles.
    """

    route: "RawRoute"
    checkpoints: list[geo.Checkpoint]
    etas: list[datetime]
    line_points: list[geo.LatLon]
    line_miles: list[float]


def _iso_z(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _label(level: risk.Level | None) -> str:
    return UNKNOWN_LABEL if level is None else level.label


def _round_or_none(value: float | None, decimals: int) -> float | None:
    return None if value is None else round(value, decimals)


def _route_cache_key(inp: PlanInput, demo: bool) -> str:
    def place(p: "Place") -> str:
        return f"{p.lat:.{PLACE_KEY_DECIMALS}f},{p.lon:.{PLACE_KEY_DECIMALS}f}"

    hour = int(inp.departure_utc.timestamp()) // SECONDS_PER_HOUR
    kind = "demo" if demo else "live"  # recorded demo routes must never serve a live plan
    return f"routes:{kind}:{place(inp.origin)}:{place(inp.destination)}:{inp.load_lb}:{hour}"


def _routes(
    inp: PlanInput, fetch_routes: Callable[..., list["RawRoute"]], demo: bool
) -> list["RawRoute"]:
    key = _route_cache_key(inp, demo)
    routes = cache.get(key)
    if routes is None:
        routes = fetch_routes(inp.origin, inp.destination, inp.load_lb, inp.departure_utc)
        cache.set(key, routes, ROUTE_CACHE_SECONDS)
    return routes[: len(ROUTE_LABELS)]


def _work(route: "RawRoute", inp: PlanInput, simplify_indices: SimplifyIndices) -> _RouteWork:
    along = geo.cumulative_miles(route.points)  # computed once per route
    checkpoints = geo.sample_checkpoints(
        route.points, inp.interval_mi, total_mi=route.distance_mi, miles=along
    )
    etas = eta.checkpoint_etas(inp.departure_utc, route.anchors, [c.mile for c in checkpoints])
    kept = simplify_indices(route.points, SIMPLIFY_TOLERANCE_MI)
    scale = route.distance_mi / along[-1]
    return _RouteWork(
        route,
        checkpoints,
        etas,
        [route.points[i] for i in kept],
        [along[i] * scale for i in kept],
    )


def _weather_json(weather: risk.Weather | None) -> dict | None:
    if weather is None:
        return None
    return {
        "gust_mph": _round_or_none(weather.gust_mph, SPEED_DECIMALS),
        "wind_mph": _round_or_none(weather.wind_mph, SPEED_DECIMALS),
        "rain_in_hr": _round_or_none(weather.rain_in_hr, RATE_DECIMALS),
        "snow_in_hr": _round_or_none(weather.snow_in_hr, RATE_DECIMALS),
    }


def _checkpoint_json(
    checkpoint: geo.Checkpoint,
    moment: datetime,
    series: object,
    weather: risk.Weather | None,
    result: risk.CheckpointRisk,
) -> dict:
    return {
        "index": checkpoint.index,
        "mile": round(checkpoint.mile, 2),
        "lat": round(checkpoint.lat, COORD_DECIMALS),
        "lon": round(checkpoint.lon, COORD_DECIMALS),
        "eta_utc": _iso_z(moment),
        "tz": getattr(series, "tz", None),
        "weather": _weather_json(weather),
        "levels": {
            "wind": _label(result.wind),
            "rain": _label(result.rain),
            "snow": _label(result.snow),
            "overall": _label(result.overall),
        },
        "incomplete": result.incomplete,
        "reason": result.reason,
    }


def _summary_json(summary: recommend.RouteSummary) -> dict:
    by_level = summary.miles_by_level

    def miles(level: risk.Level) -> float:
        return round(by_level[level], MILES_DECIMALS)

    return {
        "low_mi": miles(risk.Level.LOW),
        "moderate_mi": miles(risk.Level.MODERATE),
        "high_mi": miles(risk.Level.HIGH),
        "severe_mi": miles(risk.Level.SEVERE),
        "no_travel_mi": miles(risk.Level.NO_TRAVEL),
        "unknown_mi": round(summary.unknown_mi, MILES_DECIMALS),
        "avg_risk": _round_or_none(summary.avg_risk, AVG_RISK_DECIMALS),
        "worst": _label(summary.worst),
        "coverage": round(summary.coverage, COVERAGE_DECIMALS),
    }


WEATHER_RATE_LIMITED_NOTE = (
    "Weather is partly unavailable right now: the forecast service limit was reached. "
    "Try again in a minute."
)
WEATHER_FAILED_NOTE = (
    "Weather is partly unavailable right now: the forecast service did not respond. "
    "Try again in a minute."
)


def _notes(route_count: int, fetched: weather_client.FetchResult) -> list[str]:
    notes = []
    if route_count == 2:
        notes.append("Only 2 distinct routes found")
    if route_count == 1:
        notes.append("Only 1 route found")
    if fetched.rate_limited:
        notes.append(WEATHER_RATE_LIMITED_NOTE)
    elif fetched.incomplete:
        notes.append(WEATHER_FAILED_NOTE)
    return notes


def _request_json(inp: PlanInput, demo: bool) -> dict:
    def place(p: "Place") -> dict:
        return {"label": p.label, "lat": p.lat, "lon": p.lon}

    return {
        "origin": place(inp.origin),
        "destination": place(inp.destination),
        "departure_utc": _iso_z(inp.departure_utc),
        "load_lb": inp.load_lb,
        "interval_mi": inp.interval_mi,
        "demo": demo,
    }


def build_plan(
    inp: PlanInput,
    *,
    fetch_routes: Callable[..., list["RawRoute"]] | None = None,
    fetch_hourly: Callable[..., object] | None = None,
    simplify_indices: SimplifyIndices | None = None,
    demo: bool = False,
) -> dict:
    """Compute a plan. The returned dict is JSON-ready and is also saved as a PlanSnapshot."""
    started = time.monotonic()
    if fetch_routes is None:
        from routing.clients import routing_client

        fetch_routes = routing_client.fetch_routes
    fetch_hourly = fetch_hourly or weather_client.fetch_hourly
    simplify_indices = simplify_indices or geo.simplify_indices

    routing_started = time.monotonic()
    routes = _routes(inp, fetch_routes, demo)
    routing_ms = (time.monotonic() - routing_started) * 1000
    works = [_work(r, inp, simplify_indices) for r in routes]
    all_points = [(c.lat, c.lon) for work in works for c in work.checkpoints]
    until = max(
        max(moment for work in works for moment in work.etas),
        weather_client.forecast_horizon(inp.departure_utc),  # shared with the heatmap's request
    )
    weather_started = time.monotonic()
    fetched = fetch_hourly(all_points, until_utc=until)
    weather_ms = (time.monotonic() - weather_started) * 1000

    route_inputs: list[recommend.RouteInput] = []
    checkpoint_json: dict[str, list[dict]] = {}
    stretches: dict[str, list[dict]] = {}
    unknown_checkpoints = 0
    offset = 0
    for label, work in zip(ROUTE_LABELS, works, strict=False):
        scored: list[recommend.ScoredCheckpoint] = []
        rows: list[dict] = []
        for checkpoint, moment in zip(work.checkpoints, work.etas, strict=True):
            series = fetched.series[offset]
            offset += 1
            weather = weather_client.weather_at(series, moment)
            result = risk.classify(weather, inp.load_lb)
            unknown_checkpoints += result.overall is None
            scored.append(recommend.ScoredCheckpoint(checkpoint.mile, result.overall))
            rows.append(_checkpoint_json(checkpoint, moment, series, weather, result))
        checkpoint_json[label] = rows
        stretches[label] = _stretches(work, scored)
        route_inputs.append(
            recommend.RouteInput(label, work.route.distance_mi, work.route.duration_s, scored)
        )

    rec = recommend.recommend(route_inputs)
    summaries = {s.route_id: s for s in rec.ranked}
    plan_id = str(uuid.uuid4())
    response = {
        "plan_id": plan_id,
        "departure_utc": _iso_z(inp.departure_utc),
        "load_lb": inp.load_lb,
        "interval_mi": inp.interval_mi,
        "demo": demo,
        "heatmap_start_utc": _iso_z(heatmap.frame_start(inp.departure_utc)),
        "routes": [
            {
                "id": label,
                "distance_mi": round(work.route.distance_mi, MILES_DECIMALS),
                "duration_s": work.route.duration_s,
                "geometry": _lon_lat(work.line_points),
                "stretches": stretches[label],
                "truck_track": _truck_track(work, inp.departure_utc),
                "summary": _summary_json(summaries[label]),
                "checkpoints": checkpoint_json[label],
            }
            for label, work in zip(ROUTE_LABELS, works, strict=False)
        ],
        "recommendation": {
            "recommended_id": rec.recommended_id,
            "ranked_ids": [s.route_id for s in rec.ranked],
            "reason": rec.reason,
            "no_safe_route": rec.no_safe_route,
            "insufficient_forecast": rec.insufficient_forecast,
        },
        "notes": _notes(len(works), fetched),
    }

    PlanSnapshot.objects.create(id=plan_id, request=_request_json(inp, demo), response=response)
    logger.info(
        "plan_id=%s routes=%d checkpoints=%d weather_http_calls=%d weather_locations=%d "
        "unknown_checkpoints=%d routing_ms=%d weather_ms=%d elapsed_ms=%d",
        plan_id,
        len(works),
        len(all_points),
        fetched.http_calls,
        fetched.locations,
        unknown_checkpoints,
        routing_ms,
        weather_ms,
        (time.monotonic() - started) * 1000,
    )
    return response
