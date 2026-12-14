"""Weather risk heatmap around a planned trip: a coarse grid of cells and 49 hourly frames.

The grid covers the area within `RADIUS_MI` of any route. Each cell gets the same classification
as a checkpoint (`risk.classify`) for every hour, so the map and the route risk always agree.
The server sends levels (0 Low to 4 No Travel, -1 for no forecast) as flat integer lists indexed
`cell * HOURS + hour`, so the client only maps a level to a colour.
"""

import logging
import math
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta

from routing.clients import weather_client
from routing.services import demo, risk
from routing.services.geo import LatLon, haversine_mi

logger = logging.getLogger(__name__)

HOURS = 49  # frame 0 is the departure hour; frame 48 is two days later
SPACING_MI = 20.0
SPACING_GROWTH = 1.25
RADIUS_MI = 30.0
MAX_CELLS = 250  # each cell is a forecast location against the weather service's rate limit
MILES_PER_DEG_LAT = 69.0
DENSIFY_MI = 5.0  # route geometry is thinned, so add points before measuring distances
CELL_DECIMALS = 4
UNKNOWN = -1

Fetch = Callable[..., weather_client.FetchResult]


def _densify(path: Sequence[LatLon]) -> list[LatLon]:
    """The path with points at most `DENSIFY_MI` apart (straight lines between vertices)."""
    dense = [path[0]]
    for a, b in zip(path, path[1:], strict=False):
        steps = max(1, math.ceil(haversine_mi(a, b) / DENSIFY_MI))
        dense.extend(
            (a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps)
            for i in range(1, steps + 1)
        )
    return dense


def _grid(points: Sequence[LatLon], spacing_mi: float) -> list[LatLon]:
    """Grid cells within `RADIUS_MI` of any point. Rows are `spacing_mi` apart in latitude and
    cells `spacing_mi` apart along a row, with the grid anchored at latitude and longitude 0.

    Walks the cells around each point instead of testing every cell of the bounding box, so the
    cost follows the route length, not the map area. Flat-earth distance: exact enough at 30 mi.
    """
    lat_step = spacing_mi / MILES_PER_DEG_LAT
    lat_reach = RADIUS_MI / MILES_PER_DEG_LAT
    found: set[tuple[int, int]] = set()
    for lat, lon in points:
        for row in range(
            math.ceil((lat - lat_reach) / lat_step), math.floor((lat + lat_reach) / lat_step) + 1
        ):
            cell_lat = row * lat_step
            deg_per_mile = 1 / (MILES_PER_DEG_LAT * math.cos(math.radians(cell_lat)))
            dy = (cell_lat - lat) * MILES_PER_DEG_LAT
            reach = math.sqrt(max(RADIUS_MI**2 - dy * dy, 0.0)) * deg_per_mile
            lon_step = spacing_mi * deg_per_mile
            first, last = math.ceil((lon - reach) / lon_step), math.floor((lon + reach) / lon_step)
            found.update((row, col) for col in range(first, last + 1))
    return [
        (
            round(row * lat_step, CELL_DECIMALS),
            round(
                col * spacing_mi / (MILES_PER_DEG_LAT * math.cos(math.radians(row * lat_step))),
                CELL_DECIMALS,
            ),
        )
        for row, col in sorted(found)
    ]


def build_grid(
    paths: Sequence[Sequence[LatLon]], spacing_mi: float = SPACING_MI
) -> tuple[list[LatLon], float]:
    """Cells within `RADIUS_MI` of any path, and the spacing used.

    The spacing grows by `SPACING_GROWTH` until there are at most `MAX_CELLS` cells.
    """
    points = [p for path in paths for p in _densify(path)]
    while True:
        cells = _grid(points, spacing_mi)
        if len(cells) <= MAX_CELLS:
            return cells, spacing_mi
        spacing_mi *= SPACING_GROWTH


def _frame_levels(
    series: weather_client.HourlySeries | None, frame0: datetime, load_lb: int
) -> tuple[list[int], list[int], list[int], list[int]]:
    """Overall, wind, rain and snow level (0-4, or -1 for no forecast) for each hour of a cell."""
    columns: tuple[list[int], list[int], list[int], list[int]] = ([], [], [], [])
    for hour in range(HOURS):
        weather = weather_client.weather_at(series, frame0 + timedelta(hours=hour))
        levels = risk.factor_levels(weather, load_lb)
        for column, level in zip(columns, (levels.overall, *levels), strict=True):
            column.append(UNKNOWN if level is None else int(level))
    return columns


def frame_start(departure_utc: datetime) -> datetime:
    """Frame 0 of the heatmap: the departure time floored to the UTC hour."""
    return departure_utc.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def build_heatmap(plan: dict, fetch_hourly: Fetch | None = None) -> dict:
    """The heatmap for a saved plan response (the dict `build_plan` returned)."""
    started = time.monotonic()
    departure = datetime.fromisoformat(plan["departure_utc"].replace("Z", "+00:00"))
    if fetch_hourly is None:
        # A demo plan shows the recorded storm, so its heatmap must too.
        fetch_hourly = (
            demo.demo_providers(departure).fetch_hourly
            if plan.get("demo")
            else weather_client.fetch_hourly
        )
    frame0 = frame_start(departure)
    paths = [[(lat, lon) for lon, lat in route["geometry"]] for route in plan["routes"]]
    cells, spacing = build_grid(paths)

    weather_started = time.monotonic()
    fetched = fetch_hourly(cells, until_utc=weather_client.forecast_horizon(departure))
    weather_ms = (time.monotonic() - weather_started) * 1000
    columns: tuple[list[int], list[int], list[int], list[int]] = ([], [], [], [])
    for series in fetched.series:
        for column, levels in zip(
            columns, _frame_levels(series, frame0, plan["load_lb"]), strict=True
        ):
            column.extend(levels)

    logger.info(
        "heatmap plan_id=%s cells=%d weather_http_calls=%d weather_locations=%d "
        "weather_ms=%d elapsed_ms=%d",
        plan["plan_id"],
        len(cells),
        fetched.http_calls,
        fetched.locations,
        weather_ms,
        (time.monotonic() - started) * 1000,
    )
    return {
        "plan_id": plan["plan_id"],
        "start_utc": frame0.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "hours": HOURS,
        "partial": fetched.incomplete,  # some cells have no forecast: do not cache, retry later
        "spacing_mi": round(spacing, 2),
        "cells": {"lat": [c[0] for c in cells], "lon": [c[1] for c in cells]},
        "levels": dict(zip(("overall", "wind", "rain", "snow"), columns, strict=True)),
    }
