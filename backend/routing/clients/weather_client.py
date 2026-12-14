"""Open-Meteo hourly forecast client (no API key).

Units and meaning of each hourly variable, checked against https://open-meteo.com/en/docs and
against recorded responses (tests/fixtures/open_meteo_inch.json and open_meteo_mm.json):

- wind_gusts_10m: maximum gust over the preceding hour. wind_speed_10m: value at the timestamp.
- rain, showers, snowfall: sums over the preceding hour.
- wind_speed_unit=mph gives mph. precipitation_unit=inch converts rain, showers AND snowfall
  (the same hour reads 0.28 cm without it and 0.11 in with it, which is 0.28 / 2.54), so
  snowfall needs no extra conversion here. The recorded fixtures pin this down (test U-01).
- timeformat=unixtime gives UTC epoch seconds. timezone=auto only supplies each location's IANA
  `timezone` for display. It does change what forecast_days means (local calendar days from
  local midnight), so the request uses forecast_hours (counted from the current hour) with
  past_hours=1 instead.
- A multi-location request returns a JSON list with one entry per location. Each entry carries
  `location_id` (the request position), which is missing for the first one. A single location
  returns a plain object.
"""

import logging
import math
import time
from bisect import bisect_left
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
from django.core.cache import cache

from routing.services.risk import Weather

logger = logging.getLogger(__name__)

API_URL = "https://api.open-meteo.com/v1/forecast"
HOURLY_VARIABLES = "wind_speed_10m,wind_gusts_10m,rain,showers,snowfall"
MAX_LOCATIONS_PER_REQUEST = 100
HOURS_PER_DAY = 24
MAX_FORECAST_HOURS = 16 * HOURS_PER_DAY  # Open-Meteo's limit: 16 days
PAST_HOURS = 1  # covers a departure up to 15 min ago
TIMEOUT_S = 10.0
TOTAL_BUDGET_S = 15.0  # for one fetch_hourly call; the rest of the points become Unknown
MIN_REQUEST_TIMEOUT_S = 0.5  # less than this left of the total budget: do not send
RETRY_BACKOFF_S = 0.5
MIN_RETRY_BUDGET_S = 2.0  # no retry when less than this is left of the total budget
RETRIES = 1  # one more attempt after a timeout or a 5xx
CACHE_SECONDS = 30 * 60
# Points are grouped into cells of 0.25 degrees (about 17 mi) and the forecast is requested at the
# cell centre, so a point is at most about 11 mi from its forecast location. Open-Meteo's free
# tier is limited per location requested (600 a minute, 5,000 an hour, 10,000 a day), and a
# coarser grid keeps a long plan and its heatmap well inside that.
CELL_DEG = 0.25
CELL_DECIMALS = 3  # a centre is a multiple of 0.125, so this loses nothing
SECONDS_PER_HOUR = 3600
HTTP_TOO_MANY_REQUESTS = 429
HTTP_SERVER_ERROR = 500
MAX_REASON_CHARS = 120  # of a 429 reason, in the log

# The plan and the heatmap both ask for the forecast up to this many hours past the departure
# hour. With the same horizon, a cell shared by both (same 0.25 degree cell, same current hour)
# is fetched once and the second request is served from the cache.
HORIZON_HOURS = 48

# Outcome of one chunk request.
OK = "ok"  # includes a bad answer that is not worth a retry: that chunk is just Unknown
RATE_LIMITED = "rate_limited"
UNAVAILABLE = "unavailable"

LatLon = tuple[float, float]


@dataclass(frozen=True)
class HourlySeries:
    times: tuple[int, ...]  # epoch seconds UTC, ascending, hourly
    gust_mph: tuple[float | None, ...]  # wind_gusts_10m: maximum over the preceding hour
    wind_mph: tuple[float | None, ...]  # wind_speed_10m: value at the timestamp
    rain_in: tuple[float | None, ...]  # rain + showers; None if either is None
    snow_in: tuple[float | None, ...]  # snowfall in inches over the preceding hour
    tz: str | None


@dataclass(frozen=True)
class FetchResult:
    series: list[HourlySeries | None]  # same order and length as the input points
    http_calls: int  # for the per-plan log line
    locations: int = 0  # locations requested over HTTP (cache misses): what the quota counts
    rate_limited: bool = False  # the service answered 429
    incomplete: bool = False  # some point has no series because a request failed


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return float(value)


def _parse_location(item: object) -> HourlySeries | None:
    """One location of an Open-Meteo response, or None if it is malformed."""
    if not isinstance(item, Mapping) or not isinstance(item.get("hourly"), Mapping):
        return None
    hourly = item["hourly"]
    columns = [
        hourly.get(key)
        for key in ("time", "wind_gusts_10m", "wind_speed_10m", "rain", "showers", "snowfall")
    ]
    if not all(isinstance(c, list) for c in columns) or len({len(c) for c in columns}) != 1:
        return None
    times, gusts, winds, rains, showers, snows = columns
    if not all(isinstance(t, int) and not isinstance(t, bool) for t in times):
        return None
    rain = tuple(
        None if r is None or s is None else r + s
        for r, s in zip(map(_number, rains), map(_number, showers), strict=True)
    )
    tz = item.get("timezone")
    return HourlySeries(
        times=tuple(times),
        gust_mph=tuple(map(_number, gusts)),
        wind_mph=tuple(map(_number, winds)),
        rain_in=rain,
        snow_in=tuple(map(_number, snows)),
        tz=tz if isinstance(tz, str) else None,
    )


def _parse_response(payload: object, count: int) -> list[HourlySeries | None]:
    """Series in request order, matched by `location_id` (missing means 0)."""
    if isinstance(payload, Mapping):  # a single location comes back as a plain object
        payload = [payload]
    if not isinstance(payload, list) or len(payload) != count:
        return [None] * count
    ordered: list[HourlySeries | None] = [None] * count
    seen: set[int] = set()
    for item in payload:
        location_id = item.get("location_id", 0) if isinstance(item, Mapping) else None
        valid = isinstance(location_id, int) and 0 <= location_id < count
        if not valid or location_id in seen:
            return [None] * count
        seen.add(location_id)
        ordered[location_id] = _parse_location(item)
    return ordered


def _fetch_chunk(
    client: httpx.Client, cells: Sequence[LatLon], forecast_hours: int, deadline: float
) -> tuple[list[HourlySeries | None], int, str]:
    """Request one chunk of cells.

    Returns the series, the number of HTTP calls made, and the outcome. The caller skips the
    other chunks after RATE_LIMITED or UNAVAILABLE (errors that survived the retry).
    """
    params = {
        "latitude": ",".join(str(lat) for lat, _ in cells),
        "longitude": ",".join(str(lon) for _, lon in cells),
        "hourly": HOURLY_VARIABLES,
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "timezone": "auto",
        "timeformat": "unixtime",
        "past_hours": PAST_HOURS,
        "forecast_hours": forecast_hours,
    }
    calls = 0
    for attempt in range(RETRIES + 1):
        if attempt > 0:
            if deadline - time.monotonic() - RETRY_BACKOFF_S < MIN_RETRY_BUDGET_S:
                break
            time.sleep(RETRY_BACKOFF_S)
        # Each attempt may not run past the total budget. Too little left counts as used up (and
        # a negative timeout would make httpcore raise a ValueError, not a RequestError).
        timeout = min(TIMEOUT_S, deadline - time.monotonic())
        if timeout < MIN_REQUEST_TIMEOUT_S:
            return [None] * len(cells), calls, UNAVAILABLE
        calls += 1
        try:
            response = client.get(API_URL, params=params, timeout=timeout)
        except httpx.RequestError as error:
            logger.warning("Open-Meteo request failed (%s)", type(error).__name__)
            continue
        if response.status_code == HTTP_TOO_MANY_REQUESTS:
            logger.warning("Open-Meteo rate limit reached: %s", _limit_reason(response))
            return [None] * len(cells), calls, RATE_LIMITED
        if response.status_code >= HTTP_SERVER_ERROR:
            logger.warning("Open-Meteo server error %s", response.status_code)
            continue
        if response.status_code != httpx.codes.OK:
            logger.warning("Open-Meteo returned %s", response.status_code)
            return [None] * len(cells), calls, OK
        try:
            return _parse_response(response.json(), len(cells)), calls, OK
        except ValueError:
            logger.warning("Open-Meteo returned invalid JSON")
            return [None] * len(cells), calls, OK
    return [None] * len(cells), calls, UNAVAILABLE


def _limit_reason(response: httpx.Response) -> str:
    """Open-Meteo's `reason` for a 429, which names the limit hit (minutely, hourly or daily)."""
    try:
        reason = response.json().get("reason")
    except (ValueError, AttributeError):  # no JSON, or JSON that is not an object
        reason = None
    # One line, so the text cannot fake further log lines.
    return " ".join(str(reason).split())[:MAX_REASON_CHARS] if reason else "no reason given"


def forecast_horizon(departure_utc: datetime) -> datetime:
    """The `until_utc` the plan and the heatmap share: the departure hour plus the horizon."""
    hour = departure_utc.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    return hour + timedelta(hours=HORIZON_HOURS)


def _cell(point: LatLon) -> LatLon:
    """The centre of the `CELL_DEG` cell that contains the point."""
    lat, lon = (round((math.floor(v / CELL_DEG) + 0.5) * CELL_DEG, CELL_DECIMALS) for v in point)
    return (lat, lon)


def _cache_key(cell: LatLon, hour: int, forecast_hours: int) -> str:
    lat, lon = (f"{v:.{CELL_DECIMALS}f}" for v in cell)
    return f"open-meteo:{lat}:{lon}:{hour}:{forecast_hours}"


def _forecast_hours(now_hour: datetime, until_utc: datetime) -> int:
    """Hours to request from the current hour: enough rows to pass `until`, plus a spare.

    Rounded up to whole days, so departures a few hours apart ask for the same range and share
    their cache entries. `MAX_FORECAST_HOURS` is a whole number of days.
    """
    seconds = (until_utc - now_hour).total_seconds()
    needed = max(math.ceil(seconds / SECONDS_PER_HOUR), 0) + 2
    return min(math.ceil(needed / HOURS_PER_DAY) * HOURS_PER_DAY, MAX_FORECAST_HOURS)


def fetch_hourly(
    points: Sequence[LatLon],
    until_utc: datetime,
    client: httpx.Client | None = None,
    now_utc: datetime | None = None,
) -> FetchResult:
    """Hourly forecasts for `points`, covering at least until `until_utc`.

    A point whose data is unavailable gets None. `now_utc` is for tests.
    """
    if until_utc.tzinfo is None:
        raise ValueError("until_utc must be timezone-aware")
    now = (now_utc or datetime.now(UTC)).astimezone(UTC)
    now_hour = now.replace(minute=0, second=0, microsecond=0)
    hours = _forecast_hours(now_hour, until_utc.astimezone(UTC))
    hour_key = int(now_hour.timestamp())

    cells = [_cell(point) for point in points]
    unique = list(dict.fromkeys(cells))
    keys = {cell: _cache_key(cell, hour_key, hours) for cell in unique}
    cached = cache.get_many(keys.values())
    found: dict[LatLon, HourlySeries | None] = {
        cell: cached[key] for cell, key in keys.items() if cached.get(key) is not None
    }

    missing = [cell for cell in unique if cell not in found]
    calls = 0
    locations = 0  # only those in requests that were sent: what the quota counts
    outcome = OK
    if missing:
        own_client = client is None
        http = client or httpx.Client(timeout=TIMEOUT_S)
        deadline = time.monotonic() + TOTAL_BUDGET_S
        try:
            for start in range(0, len(missing), MAX_LOCATIONS_PER_REQUEST):
                chunk = missing[start : start + MAX_LOCATIONS_PER_REQUEST]
                if outcome != OK or time.monotonic() >= deadline:
                    outcome = UNAVAILABLE if outcome == OK else outcome
                    results = [None] * len(chunk)
                else:
                    results, chunk_calls, outcome = _fetch_chunk(http, chunk, hours, deadline)
                    calls += chunk_calls
                    locations += len(chunk) if chunk_calls else 0
                found.update(zip(chunk, results, strict=True))
                cache.set_many(
                    {keys[c]: s for c, s in zip(chunk, results, strict=True) if s is not None},
                    CACHE_SECONDS,
                )
        finally:
            if own_client:
                http.close()
    return FetchResult(
        [found[cell] for cell in cells],
        calls,
        locations=locations,
        rate_limited=outcome == RATE_LIMITED,
        incomplete=any(found[cell] is None for cell in unique),
    )


def weather_at(series: HourlySeries | None, eta_utc: datetime) -> Weather | None:
    """Weather for an arrival time. None (Unknown) when the forecast does not cover it."""
    if series is None:
        return None
    if eta_utc.tzinfo is None:
        raise ValueError("eta_utc must be timezone-aware")
    eta = eta_utc.timestamp()
    times = series.times
    # Each row covers the hour before it, so gust, rain and snow come from the first row >= ETA.
    row = bisect_left(times, eta)
    if row == len(times) or times[0] - eta >= SECONDS_PER_HOUR:
        return None
    # Sustained wind is an instant value: take the nearest row, a tie goes to the earlier one.
    nearest = row
    if row > 0 and eta - times[row - 1] <= times[row] - eta:
        nearest = row - 1
    return Weather(
        gust_mph=series.gust_mph[row],
        rain_in_hr=series.rain_in[row],
        snow_in_hr=series.snow_in[row],
        wind_mph=series.wind_mph[nearest],
    )
