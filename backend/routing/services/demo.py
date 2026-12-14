"""Winter storm demo data: a fixed Chicago, IL to Denver, CO trip with recorded routing and weather.

Routes are the recorded TomTom response for the trip (demo_data/tomtom_chicago_denver.json).
Weather is real: Winter Storm Elliott, hourly Open-Meteo Historical Forecast data recorded for
22 Dec 2022 03:00 UTC to 25 Dec 2022 10:00 UTC (80 hours) on a 0.5 degree grid along the corridor
(demo_data/demo_storm_elliott.json). Only the timestamps are shifted: the recorded storm's
first hour is moved to the departure hour, so the storm hits the trip the same way whenever the
user leaves. Everything else (load weight, checkpoint interval) is scored live.

The providers have the same signatures as routing_client.fetch_routes and
weather_client.fetch_hourly, so the plan pipeline runs on them unchanged.
"""

import json
import math
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from functools import cache, partial
from pathlib import Path
from typing import NamedTuple

from routing.clients.routing_client import Place, RawRoute, parse_route
from routing.clients.weather_client import FetchResult, HourlySeries
from routing.services.geo import LatLon

DATA_DIR = Path(__file__).resolve().parents[1] / "demo_data"
ROUTES_FILE = "tomtom_chicago_denver.json"
STORM_FILE = "demo_storm_elliott.json"
DEMO_ORIGIN = Place("Chicago, IL", 41.8781, -87.6298)
DEMO_DESTINATION = Place("Denver, CO", 39.7392, -104.9903)
SECONDS_PER_HOUR = 3600
LOOKUP_DECIMALS = 1  # points are matched to a recorded cell in groups of 0.1 degrees


class Providers(NamedTuple):
    fetch_routes: Callable[..., list[RawRoute]]
    fetch_hourly: Callable[..., FetchResult]


@cache
def _recorded_routes() -> tuple[RawRoute, ...]:
    raw = json.loads((DATA_DIR / ROUTES_FILE).read_text())
    return tuple(parse_route(route) for route in raw["routes"])


@cache
def _storm() -> dict:
    return json.loads((DATA_DIR / STORM_FILE).read_text())


def demo_fetch_routes(
    origin: Place, destination: Place, load_lb: int, departure_utc: datetime
) -> list[RawRoute]:
    """The recorded routes. The trip is fixed, so the places, weight and time are ignored."""
    return list(_recorded_routes())


def _nearest_cell(point: LatLon) -> dict:
    """The recorded cell closest to `point` (longitude scaled by latitude)."""
    x_scale = math.cos(math.radians(point[0]))
    return min(
        _storm()["cells"],
        key=lambda c: (c["lat"] - point[0]) ** 2 + ((c["lon"] - point[1]) * x_scale) ** 2,
    )


def _series(cell: dict, first_hour: int) -> HourlySeries:
    hours = _storm()["hours"]
    return HourlySeries(
        times=tuple(first_hour + i * SECONDS_PER_HOUR for i in range(hours)),
        gust_mph=tuple(cell["gust"]),
        wind_mph=tuple(cell["wind"]),
        rain_in=tuple(cell["rain"]),
        snow_in=tuple(cell["snow"]),
        tz=cell["tz"],
    )


def demo_fetch_hourly(
    points: Sequence[LatLon], until_utc: datetime, departure_utc: datetime
) -> FetchResult:
    """The recorded storm at the nearest cell of each point, starting at the departure hour.

    `until_utc` is accepted for the same signature as the real client; the recording covers
    80 hours, and a time beyond it simply has no forecast (Unknown).
    """
    if departure_utc.tzinfo is None:
        raise ValueError("departure_utc must be timezone-aware")
    departure = departure_utc.astimezone(UTC)
    first_hour = int(departure.replace(minute=0, second=0, microsecond=0).timestamp())
    by_key: dict[LatLon, HourlySeries] = {}
    series: list[HourlySeries | None] = []
    for lat, lon in points:
        key = (round(lat, LOOKUP_DECIMALS), round(lon, LOOKUP_DECIMALS))
        if key not in by_key:
            by_key[key] = _series(_nearest_cell((lat, lon)), first_hour)
        series.append(by_key[key])
    return FetchResult(series, http_calls=0)


def demo_providers(departure_utc: datetime) -> Providers:
    """Both demo functions, with the weather shifted to start at `departure_utc`."""
    return Providers(demo_fetch_routes, partial(demo_fetch_hourly, departure_utc=departure_utc))
