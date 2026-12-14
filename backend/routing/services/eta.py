"""Arrival times along a route, from the routing provider's cumulative drive-time anchors.

Pure Python: no Django imports and no I/O. Times are interpolated linearly by mile between
anchors; distance is never multiplied by a constant speed. Everything is calculated in UTC.
"""

import math
from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

START_TOLERANCE = 1e-6  # the first anchor must be this close to mile 0 and second 0
END_TOLERANCE_MI = 0.01  # a mile this far past the last anchor clamps to it


@dataclass(frozen=True)
class TimeAnchor:
    mile: float  # same scale as geo.Checkpoint.mile (the routing API's distance)
    seconds: float  # cumulative drive seconds from departure


def _validate_anchors(anchors: Sequence[TimeAnchor]) -> None:
    if len(anchors) < 2:
        raise ValueError("at least 2 time anchors are needed")
    if not all(math.isfinite(a.mile) and math.isfinite(a.seconds) for a in anchors):
        raise ValueError("anchor miles and seconds must be finite")
    if abs(anchors[0].mile) > START_TOLERANCE or abs(anchors[0].seconds) > START_TOLERANCE:
        raise ValueError("the first anchor must be at mile 0 and second 0")
    for before, after in zip(anchors, anchors[1:], strict=False):
        if after.mile < before.mile or after.seconds < before.seconds:
            raise ValueError("anchor miles and seconds must not decrease")


def _interpolate(anchors: Sequence[TimeAnchor], mile: float) -> float:
    """Drive seconds at `mile`; anchors must already be validated."""
    if not math.isfinite(mile) or mile < 0:
        raise ValueError(f"mile must be a finite number >= 0, got {mile!r}")
    last = anchors[-1]
    if mile > last.mile + END_TOLERANCE_MI:
        raise ValueError(f"mile {mile} is beyond the end of the route ({last.mile})")
    miles = [a.mile for a in anchors]
    # bisect_left finds the first anchor at or past `mile`, so a repeated mile
    # (a stop) gives the earliest time the truck reaches it.
    index = bisect_left(miles, min(mile, last.mile))
    after = anchors[index]
    if after.mile == min(mile, last.mile) or index == 0:
        return after.seconds
    before = anchors[index - 1]
    fraction = (mile - before.mile) / (after.mile - before.mile)  # after.mile > before.mile here
    return before.seconds + fraction * (after.seconds - before.seconds)


def eta_seconds(anchors: Sequence[TimeAnchor], mile: float) -> float:
    _validate_anchors(anchors)
    return _interpolate(anchors, mile)


def mile_at_seconds(anchors: Sequence[TimeAnchor], seconds: float) -> float:
    """The mile the truck has reached after `seconds` of driving: the inverse of `eta_seconds`.

    Linear between anchors. Where several anchors share a time, the earliest mile is returned.
    """
    _validate_anchors(anchors)
    last = anchors[-1]
    if not math.isfinite(seconds) or seconds < 0 or seconds > last.seconds + START_TOLERANCE:
        raise ValueError(f"seconds must be between 0 and {last.seconds}, got {seconds!r}")
    times = [a.seconds for a in anchors]
    index = bisect_left(times, min(seconds, last.seconds))
    after = anchors[index]
    if after.seconds == min(seconds, last.seconds) or index == 0:
        return after.mile
    before = anchors[index - 1]
    fraction = (seconds - before.seconds) / (after.seconds - before.seconds)
    return before.mile + fraction * (after.mile - before.mile)


def checkpoint_etas(
    departure_utc: datetime, anchors: Sequence[TimeAnchor], miles: Sequence[float]
) -> list[datetime]:
    offset = departure_utc.utcoffset()
    if departure_utc.tzinfo is None or offset != timedelta(0):
        raise ValueError("departure_utc must be a timezone-aware UTC datetime")
    _validate_anchors(anchors)
    departure_utc = departure_utc.astimezone(UTC)  # a zero-offset zone such as London in winter
    return [departure_utc + timedelta(seconds=_interpolate(anchors, mile)) for mile in miles]
