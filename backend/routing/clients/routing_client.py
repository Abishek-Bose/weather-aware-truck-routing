"""TomTom routing and geocoding client.

Parameters and fields, checked against the TomTom docs (docs.tomtom.com):

- Calculate Route (Routing v1): `travelMode=truck`, `vehicleWeight` in kilograms,
  `vehicleCommercial`, `maxAlternatives` 0-5, and `departAt` as an RFC 3339 date-time or `now`.
- Guidance (`instructionsType=coded`): each instruction's `routeOffsetInMeters` is "the distance
  from the start of the route to the point of the instruction" and `travelTimeInSeconds` is "the
  estimated travel time up to the point corresponding to routeOffsetInMeters" (docs page
  routing-api/documentation/routing/guidance-instructions). That is cumulative from the start;
  the recorded responses confirm it (non-decreasing, and the last instruction equals the summary
  even through a waypoint). They become the time anchors for ETA interpolation.
- `vehicleMaxSpeed` is in km/h. Without it TomTom's truck times average about 73 mph.
- `avoid=borderCrossings` keeps the optional detours inside the US.
- `extendedRouteRepresentation=travelTime` was tried: its `progress` list has times at only
  33 to 104 key points per route (gaps up to 526 mi), no denser than the instructions, and
  merging both lists gave decreasing times on two routes. The instructions are used alone.
- Search v2 geocode: results[].address.freeformAddress and results[].position.{lat, lon}.

The API key is read from the environment and sent as a query parameter. It is never logged,
and no exception message built here includes a URL.
"""

import hashlib
import logging
import math
import os
import time
from bisect import bisect_left
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote

import httpx
from django.core.cache import cache

from routing.services.eta import TimeAnchor
from routing.services.geo import MI_PER_DEGREE, LatLon, cumulative_miles, haversine_mi

logger = logging.getLogger(__name__)

ROUTE_URL = "https://api.tomtom.com/routing/1/calculateRoute/{locations}/json"
GEOCODE_URL = "https://api.tomtom.com/search/2/geocode/{query}.json"
TIMEOUT_S = 10.0
RETRY_BACKOFF_S = 0.5
RETRIES = 1  # one more attempt after a timeout or a 5xx
HTTP_SERVER_ERROR = 500
METERS_PER_MILE = 1609.344
LB_TO_KG = 0.45359237
TRACTOR_TRAILER_LB = 35_000  # empty tractor and trailer, added to the cargo load
MAX_GROSS_LB = 80_000
MAX_ALTERNATIVES = 2
ROUTES_WANTED = 3
DUPLICATE_SHARE = 0.9  # a route sharing more than this much of its length is a duplicate
NEAR_MI = 0.3  # a point this close to another route counts as shared
SAMPLE_GAP_MI = 0.25  # routes are resampled evenly by length to this spacing before comparing
MAX_DETOUR_RATIO = 1.5  # a detour longer than this times the main route is dropped
DETOUR_BUDGET_S = 10.0  # total time for the optional detour requests
MAX_SPEED_KMH = 105  # about 65 mph; the provider's own truck speed is faster than a driver's
MIN_REQUEST_TIMEOUT_S = 0.5
DETOUR_OFFSET_SHARE = 0.12  # via point distance, as a share of the straight-line trip
MIN_DETOUR_TRIP_MI = 1.0
GEOCODE_MIN_CHARS = 3
GEOCODE_LIMIT = 5
GEOCODE_CACHE_SECONDS = 24 * 60 * 60
NO_ROUTE_CODES = ("NO_ROUTE_FOUND", "MAP_MATCHING_FAILURE")


@dataclass(frozen=True)
class Place:
    label: str
    lat: float
    lon: float


@dataclass(frozen=True)
class RawRoute:
    points: list[LatLon]  # (lat, lon), dense, as returned
    distance_mi: float
    duration_s: int
    anchors: list[TimeAnchor]  # (0, 0) first, (distance_mi, duration_s) last


class RoutingError(Exception):
    """Message is safe to show the user; it never includes the API key."""


class NoRouteError(RoutingError):
    pass


class UnavailableError(RoutingError):
    """The service timed out or kept failing, after the retry."""


def gross_weight_kg(load_lb: int) -> int:
    """Truck plus load in kilograms, capped at the 80,000 lb legal limit."""
    return round(min(load_lb + TRACTOR_TRAILER_LB, MAX_GROSS_LB) * LB_TO_KG)


def _api_key() -> str:
    key = os.environ.get("ROUTING_API_KEY", "").strip()
    if not key:
        raise RoutingError("The routing service is not configured")
    return key


def _get(
    client: httpx.Client | None,
    url: str,
    params: dict[str, object],
    deadline: float | None = None,
) -> httpx.Response:
    """GET with a timeout and one retry on a timeout or 5xx. Raises RoutingError on 4xx.

    `deadline` is a time.monotonic() value; no request starts or waits past it.
    """
    own_client = client is None
    client = client or httpx.Client(timeout=TIMEOUT_S)
    try:
        for attempt in range(RETRIES + 1):
            if attempt:
                time.sleep(RETRY_BACKOFF_S)
            timeout = TIMEOUT_S
            if deadline is not None:
                timeout = min(TIMEOUT_S, deadline - time.monotonic())
                if timeout < MIN_REQUEST_TIMEOUT_S:
                    break
            try:
                response = client.get(url, params={**params, "key": _api_key()}, timeout=timeout)
            except httpx.RequestError as error:
                logger.warning("TomTom request failed (%s)", type(error).__name__)
                continue
            if response.status_code >= HTTP_SERVER_ERROR:
                logger.warning("TomTom server error %s", response.status_code)
                continue
            if response.status_code != httpx.codes.OK:
                raise _client_error(response)
            return response
        raise UnavailableError("The routing service is unavailable, try again shortly")
    finally:
        if own_client:
            client.close()


def _client_error(response: httpx.Response) -> RoutingError:
    try:
        code = str(response.json()["detailedError"]["code"])
    except (ValueError, KeyError, TypeError):
        code = ""
    logger.warning("TomTom returned %s %s", response.status_code, code)
    if code in NO_ROUTE_CODES:
        return NoRouteError("No drivable route was found between these places")
    return RoutingError("The routing service could not handle this request")


def _depart_at(departure_utc: datetime, now_utc: datetime) -> str:
    if departure_utc <= now_utc:
        return "now"
    return departure_utc.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_route(raw: dict) -> RawRoute:
    summary = raw["summary"]
    distance_mi = summary["lengthInMeters"] / METERS_PER_MILE
    duration_s = int(summary["travelTimeInSeconds"])
    points: list[LatLon] = []
    for leg in raw["legs"]:
        leg_points = [(p["latitude"], p["longitude"]) for p in leg["points"]]
        # A leg starts where the previous one ended.
        points.extend(leg_points[1:] if points and leg_points[:1] == points[-1:] else leg_points)
    return RawRoute(points, distance_mi, duration_s, _anchors(raw, distance_mi, duration_s))


def _anchors(raw: dict, distance_mi: float, duration_s: int) -> list[TimeAnchor]:
    """(0, 0), the guidance instructions, then (distance, duration), kept non-decreasing."""
    instructions = sorted(
        (i["routeOffsetInMeters"], i["travelTimeInSeconds"])
        for i in raw["guidance"]["instructions"]
    )
    anchors = [TimeAnchor(0.0, 0.0)]
    for offset_m, seconds in instructions:
        mile = min(max(offset_m / METERS_PER_MILE, anchors[-1].mile), distance_mi)
        anchors.append(TimeAnchor(mile, min(max(seconds, anchors[-1].seconds), duration_s)))
    anchors.append(TimeAnchor(distance_mi, float(duration_s)))
    return anchors


class _Shape:
    """A route resampled evenly by length, on a flat projection, with a lookup grid.

    Each sample is stored in its own grid cell and the 8 around it, so finding the samples near
    a point is one lookup followed by a true distance check.
    """

    def __init__(self, points: list[LatLon], x_scale: float):
        self.samples = _resample(points, x_scale)
        self.grid: dict[tuple[int, int], list[tuple[float, float]]] = {}
        for x, y in self.samples:
            cx, cy = _cell(x, y)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    self.grid.setdefault((cx + dx, cy + dy), []).append((x, y))

    def shared_fraction(self, other: "_Shape") -> float:
        """Share of this route's length lying within NEAR_MI of `other`."""
        near = sum(
            any(math.hypot(x - ox, y - oy) <= NEAR_MI for ox, oy in other.grid.get(_cell(x, y), ()))
            for x, y in self.samples
        )
        return near / len(self.samples)


def _cell(x: float, y: float) -> tuple[int, int]:
    return math.floor(x / NEAR_MI), math.floor(y / NEAR_MI)


def _resample(points: list[LatLon], x_scale: float) -> list[tuple[float, float]]:
    """Points spaced evenly by length (about SAMPLE_GAP_MI), as flat (x, y) miles."""
    miles = cumulative_miles(points)
    count = max(math.ceil(miles[-1] / SAMPLE_GAP_MI), 1)
    samples = []
    i = 0
    for k in range(count + 1):
        target = miles[-1] * k / count
        while i < len(points) - 2 and miles[i + 1] < target:
            i += 1
        span = miles[i + 1] - miles[i]
        f = (target - miles[i]) / span if span > 0 else 0.0
        lat = points[i][0] + f * (points[i + 1][0] - points[i][0])
        lon = points[i][1] + f * (points[i + 1][1] - points[i][1])
        samples.append((lon * x_scale * MI_PER_DEGREE, lat * MI_PER_DEGREE))
    return samples


def _is_duplicate(shape: _Shape, kept: list[_Shape]) -> bool:
    return any(shape.shared_fraction(k) > DUPLICATE_SHARE for k in kept)


def _detour_points(main: RawRoute, origin: Place, destination: Place) -> list[Place]:
    """Two via points: the middle of the main route pushed 12% of the trip to each side."""
    trip_mi = haversine_mi((origin.lat, origin.lon), (destination.lat, destination.lon))
    if trip_mi < MIN_DETOUR_TRIP_MI:
        return []
    miles = cumulative_miles(main.points)
    mid = main.points[min(bisect_left(miles, miles[-1] / 2), len(miles) - 1)]
    x_scale = math.cos(math.radians(mid[0]))
    dx = (destination.lon - origin.lon) * x_scale
    dy = destination.lat - origin.lat
    norm = math.hypot(dx, dy)
    offset_deg = DETOUR_OFFSET_SHARE * trip_mi / MI_PER_DEGREE
    places = []
    for side in (1, -1):
        lat = mid[0] + side * offset_deg * dx / norm
        lon = mid[1] - side * offset_deg * dy / norm / x_scale
        places.append(Place("via", lat, lon))
    return places


def _fetch(
    client: httpx.Client | None,
    stops: list[Place],
    alternatives: int,
    params: dict[str, object],
    deadline: float | None = None,
) -> list[RawRoute]:
    locations = ":".join(f"{p.lat:.5f},{p.lon:.5f}" for p in stops)
    response = _get(
        client,
        ROUTE_URL.format(locations=locations),
        {**params, "maxAlternatives": alternatives},
        deadline,
    )
    try:
        return [parse_route(r) for r in response.json()["routes"]]
    except (ValueError, KeyError, TypeError) as error:
        logger.warning("TomTom route response not understood (%s)", type(error).__name__)
        raise RoutingError("The routing service returned an unexpected response") from error


def fetch_routes(
    origin: Place,
    destination: Place,
    load_lb: int,
    departure_utc: datetime,
    client: httpx.Client | None = None,
    now_utc: datetime | None = None,
) -> list[RawRoute]:
    """Up to 3 distinct truck routes, the provider's main route first. `now_utc` is for tests."""
    params: dict[str, object] = {
        "travelMode": "truck",
        "vehicleWeight": gross_weight_kg(load_lb),
        "vehicleCommercial": "true",
        "vehicleMaxSpeed": MAX_SPEED_KMH,
        "instructionsType": "coded",
        "departAt": _depart_at(departure_utc, now_utc or datetime.now(UTC)),
    }
    found = _fetch(client, [origin, destination], MAX_ALTERNATIVES, params)
    if not found:
        raise NoRouteError("No drivable route was found between these places")
    mid_lat = sum(lat for lat, _ in found[0].points) / len(found[0].points)
    x_scale = math.cos(math.radians(mid_lat))
    kept: list[RawRoute] = []
    shapes: list[_Shape] = []
    for route in found:
        shape = _Shape(route.points, x_scale)
        if not _is_duplicate(shape, shapes):
            kept.append(route)
            shapes.append(shape)
    deadline = time.monotonic() + DETOUR_BUDGET_S
    for via in _detour_points(kept[0], origin, destination):
        if len(kept) >= ROUTES_WANTED:
            break
        try:
            detours = _fetch(
                client,
                [origin, via, destination],
                0,
                {**params, "avoid": "borderCrossings"},
                deadline,
            )
        except UnavailableError:
            break  # the service is slow or down; give up on the optional detours
        except RoutingError:
            continue  # this via point has no route; try the other side
        if not detours or detours[0].distance_mi > MAX_DETOUR_RATIO * kept[0].distance_mi:
            continue
        shape = _Shape(detours[0].points, x_scale)
        if not _is_duplicate(shape, shapes):
            kept.append(detours[0])
            shapes.append(shape)
    return kept


def geocode(query: str, client: httpx.Client | None = None) -> list[Place]:
    """Up to 5 US places matching `query`; nothing is fetched for under 3 characters."""
    query = query.strip()
    if len(query) < GEOCODE_MIN_CHARS:
        return []
    cache_key = "tomtom-geocode:" + hashlib.sha1(query.lower().encode()).hexdigest()
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    response = _get(
        client,
        GEOCODE_URL.format(query=quote(query, safe="")),
        {"typeahead": "true", "limit": GEOCODE_LIMIT, "countrySet": "US"},
    )
    try:
        places = [
            Place(r["address"]["freeformAddress"], r["position"]["lat"], r["position"]["lon"])
            for r in response.json()["results"]
        ]
    except (ValueError, KeyError, TypeError) as error:
        logger.warning("TomTom geocode response not understood (%s)", type(error).__name__)
        raise RoutingError("The search service returned an unexpected response") from error
    cache.set(cache_key, places, GEOCODE_CACHE_SECONDS)
    return places
