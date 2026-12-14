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
MI_PER_DEGREE = EARTH_RADIUS_MI * math.pi / 180  # along a meridian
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
    lats = [math.radians(lat) for lat, _ in points]
    lons = [math.radians(lon) for _, lon in points]
    cos_lats = [math.cos(lat) for lat in lats]
    miles = [0.0]
    for i in range(1, len(points)):
        h = (
            math.sin((lats[i] - lats[i - 1]) / 2) ** 2
            + cos_lats[i - 1] * cos_lats[i] * math.sin((lons[i] - lons[i - 1]) / 2) ** 2
        )
        miles.append(miles[-1] + 2 * EARTH_RADIUS_MI * math.asin(math.sqrt(h)))
    return miles


def simplify_indices(points: Sequence[LatLon], tolerance_mi: float) -> list[int]:
    """Douglas-Peucker: indices of the points kept (ascending, both ends included), so that the
    kept points are within `tolerance_mi` of the original line.

    For drawing only; checkpoints keep using the full geometry. Distances are measured on a
    local flat projection, which is accurate at the scale of the tolerance.
    """
    if not (math.isfinite(tolerance_mi) and tolerance_mi >= 0):
        raise ValueError("tolerance_mi must be zero or positive and finite")
    if len(points) < 3:
        return list(range(len(points)))
    x_scale = math.cos(math.radians(sum(lat for lat, _ in points) / len(points)))
    xs = [lon * x_scale * MI_PER_DEGREE for _, lon in points]
    ys = [lat * MI_PER_DEGREE for lat, _ in points]
    tolerance_sq = tolerance_mi * tolerance_mi
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    pending = [(0, len(points) - 1)]
    while pending:
        first, last = pending.pop()
        far_index = _farthest(xs, ys, first, last)
        if far_index[1] > tolerance_sq:
            keep[far_index[0]] = True
            pending.extend([(first, far_index[0]), (far_index[0], last)])
    return [i for i, kept in enumerate(keep) if kept]


def _farthest(xs: Sequence[float], ys: Sequence[float], first: int, last: int) -> tuple[int, float]:
    """The point strictly between `first` and `last` farthest from the chord, and its squared
    distance (flat projection)."""
    ax, ay = xs[first], ys[first]
    dx, dy = xs[last] - ax, ys[last] - ay
    length_sq = dx * dx + dy * dy
    far_index, far_sq = first, -1.0
    for i in range(first + 1, last):
        px, py = xs[i] - ax, ys[i] - ay
        along = px * dx + py * dy  # the point's projection on the chord, times the chord length
        if along <= 0 or length_sq == 0:
            ex, ey = px, py
        elif along >= length_sq:
            ex, ey = px - dx, py - dy
        else:
            t = along / length_sq
            ex, ey = px - t * dx, py - t * dy
        distance_sq = ex * ex + ey * ey
        if distance_sq > far_sq:
            far_index, far_sq = i, distance_sq
    return far_index, far_sq


def sample_checkpoints(
    points: Sequence[LatLon],
    interval_mi: float,
    total_mi: float | None = None,
    miles: Sequence[float] | None = None,
) -> list[Checkpoint]:
    """Place a checkpoint at the origin, every `interval_mi`, and at the destination.

    `total_mi`, when given, rescales the polyline so the route ends exactly there. `miles` is
    `cumulative_miles(points)` when the caller already has it.
    """
    _validate(points, interval_mi, total_mi)
    miles = cumulative_miles(points) if miles is None else miles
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
