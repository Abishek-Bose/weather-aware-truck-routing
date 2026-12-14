"""Weather checkpoint placement along a route.

Pure Python: no Django imports and no I/O. Works on (lat, lon) points in degrees. US routes
only: there is no antimeridian handling.
The input geometry must be dense (consecutive points at most a few miles apart), because
positions are interpolated linearly in lat/lon.

Checkpoints sit at mile 0, then every interval, plus one at the destination. The last interval
mark is dropped when it falls within min(0.5 mi, 5% of the interval) of the destination. Each
checkpoint carries the polyline segment it lies on and its fraction along it, so a later step
can interpolate the routing API's cumulative travel time the same way.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

EARTH_RADIUS_MI = 3958.7613  # mean Earth radius
MAX_END_GAP_MI = 0.5  # an interval mark this close to the destination is dropped
END_GAP_SHARE = 0.05  # ... or this share of the interval, if smaller
TOTAL_RATIO_RANGE = (0.8, 1.25)  # allowed total_mi / polyline length (catches m or km as mi)

LatLon = tuple[float, float]  # (lat, lon) in degrees


@dataclass(frozen=True)
class Checkpoint:
    index: int  # 0-based order along the route
    mile: float  # distance from the origin along the route
    lat: float
    lon: float
    segment: int  # i such that the checkpoint lies on points[i] -> points[i+1]
    fraction: float  # 0..1 position within that segment, by distance


def haversine_mi(a: LatLon, b: LatLon) -> float:
    """Great-circle distance in miles between two (lat, lon) points."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MI * math.asin(math.sqrt(h))


def cumulative_miles(points: Sequence[LatLon]) -> list[float]:
    """Miles from the first point to each point; same length as `points`, first is 0.0."""
    miles = [0.0]
    for prev, cur in zip(points, points[1:], strict=False):
        miles.append(miles[-1] + haversine_mi(prev, cur))
    return miles


def sample_checkpoints(
    points: Sequence[LatLon],
    interval_mi: float,
    total_mi: float | None = None,
) -> list[Checkpoint]:
    """Place a checkpoint at the origin, every `interval_mi`, and at the destination.

    `total_mi`, when given, rescales the polyline so the route ends exactly there.
    """
    _validate(points, interval_mi, total_mi)
    miles = cumulative_miles(points)
    if miles[-1] <= 0:
        raise ValueError("route has zero length")
    total = miles[-1] if total_mi is None else total_mi
    if not TOTAL_RATIO_RANGE[0] <= total / miles[-1] <= TOTAL_RATIO_RANGE[1]:
        raise ValueError("total_mi does not match the polyline length")
    scale = total / miles[-1]
    end_gap = min(MAX_END_GAP_MI, END_GAP_SHARE * interval_mi)
    miles = [m * scale for m in miles]
    last_segment = len(points) - 2

    checkpoints = [Checkpoint(0, 0.0, *points[0], segment=0, fraction=0.0)]
    segment = 0
    step = 1
    while step * interval_mi < total - end_gap:
        mile = step * interval_mi
        while segment < last_segment and miles[segment + 1] <= mile:
            segment += 1
        start, end = miles[segment], miles[segment + 1]
        fraction = (mile - start) / (end - start)
        lat = points[segment][0] + fraction * (points[segment + 1][0] - points[segment][0])
        lon = points[segment][1] + fraction * (points[segment + 1][1] - points[segment][1])
        checkpoints.append(Checkpoint(step, mile, lat, lon, segment, fraction))
        step += 1
    checkpoints.append(Checkpoint(step, total, *points[-1], segment=last_segment, fraction=1.0))
    return checkpoints


def _validate(points: Sequence[LatLon], interval_mi: float, total_mi: float | None) -> None:
    if len(points) < 2:
        raise ValueError("need at least 2 points")
    for lat, lon in points:
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("coordinates must be finite and in range")
    if not (math.isfinite(interval_mi) and interval_mi > 0):
        raise ValueError("interval_mi must be positive and finite")
    if total_mi is not None and not (math.isfinite(total_mi) and total_mi > 0):
        raise ValueError("total_mi must be positive and finite")
