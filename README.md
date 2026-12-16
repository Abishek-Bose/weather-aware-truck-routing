# Weather-Aware Truck Routing

A React and Django app that picks the safest truck route by checking the forecast where the truck will be, at the time it gets there. You enter an origin, a destination, a departure time and a load weight. The app returns up to three truck routes, scores the weather risk every 10, 25 or 50 miles, recommends one route with a plain reason, and draws a risk heatmap with a 0 to 48 hour slider.

- **Live app:** https://truck-weather-routing-ivory.vercel.app (API: https://truck-weather-routing-api-two.vercel.app/api/health)
- **Walkthrough video:** TODO

## How a plan is built

```
place search      TomTom Search geocode (typeahead, US only)
      |
truck routes      TomTom Routing: up to 3 routes, truck mode, gross weight, 65 mph cap
      |
checkpoints       every 10 / 25 / 50 mi along each route, plus the origin and destination
      |
ETA               each checkpoint's arrival time, from TomTom's time anchors
      |
weather           Open-Meteo hourly forecast at the checkpoint, for the ETA hour
      |
risk              one level per checkpoint (worst of gust, rain, snow; load-aware gusts)
      |
ranking           miles per level for each route, then the ranking rules
      |
stretches, map    route cut into runs of one level; heatmap built from the same rules
```

Django makes every outside call and holds the API key. The browser only renders what the API returns.

- **Truck weight.** Gross weight is `min(load + 35,000, 80,000)` lb, sent to TomTom in kg. The load field accepts 0 to 80,000 lb.
- **Speed.** Requests send `vehicleMaxSpeed=105` km/h (about 65 mph). Without it TomTom's truck times were faster than a driver would manage.
- **Departure.** The server accepts a departure from 15 minutes ago to 7 days ahead. A departure in the past is sent to TomTom as "now".
- **Checkpoints.** One at mile 0, then every N miles, plus one at the destination. A mark within `min(0.5 mi, 5% of N)` of the destination is dropped, so there is no second marker next to it.
- **ETA.** TomTom's guidance instructions give the distance and cumulative drive time at each point. The ETA of a checkpoint is interpolated linearly by mile between those anchors. Everything is calculated in UTC and converted to local time only for display.
- **Weather.** Open-Meteo hourly data for each checkpoint, grouped into 0.25 degree cells, cached for 30 minutes. Units are mph and inches per hour. Rows are stamped at the end of each hour, so gust, rain and snow come from the first row at or after the ETA, and sustained wind comes from the nearest row. A time outside the forecast, or no data, gives Unknown.
- **Three routes.** TomTom is asked for up to 2 alternatives. A route sharing more than 90% of its length (within 0.3 mi) with a kept route is dropped. If fewer than 3 remain, up to 2 detours are planned through via points: the middle of the main route, pushed sideways by 12% of the straight-line trip. Detours avoid border crossings, and a detour longer than 1.5 times the main route is dropped. The app shows what it found (1 to 3) with a note.

## Risk rules

Each checkpoint has a level for gust, rain and snow. The **worst factor wins**.

| Level | Gust (mph) | Rain (in/hr) | Snow (in/hr) |
|---|---|---|---|
| Low | below 25 | below 0.10 | below 0.5 |
| Moderate | 25 or more | 0.10 or more | 0.5 or more |
| High | 35 or more | 0.25 or more | 1.0 or more |
| Severe | 45 or more | 0.50 or more | 2.0 or more |
| No Travel | 55 or more | more than 1.00 | more than 3.0 |

The lower edge of every band is included. For rain and snow, the No Travel band starts strictly above its threshold, so 1.00 in/hr of rain is Severe and 3.0 in/hr of snow is Severe.

**Load rules.** A heavy load moves a gust up one level:

- Gust 35 to under 45 mph: High becomes **Severe** above 40,000 lb (40,000 lb itself stays High).
- Gust 45 to under 55 mph: Severe becomes **No Travel** above 30,000 lb (30,000 lb itself stays Severe).
- Other gusts do not depend on load. Rain and snow do not depend on load.

Other rules:

- **Missing weather is Unknown, never Low.** If one or two factors are missing, the level comes from the others and the checkpoint is marked incomplete. If all three are missing it is Unknown.
- **Gusts set the wind level.** Sustained wind speed is returned and shown for context, but it is never classified.
- Numbers are rounded to 9 decimals before comparing, which only removes float noise. A gust above 250 mph, or rain or snow above 20 in/hr, is treated as bad data and counted as missing.

## How routes are ranked

Each checkpoint owns the road from halfway back to the previous checkpoint to halfway on to the next. A route's risk is measured in miles per level, not in checkpoint counts. Routes are sorted by these rules, in order. Each rule only matters if the earlier ones tie.

1. Routes with no No Travel miles come before routes with some.
2. Routes with enough forecast come before routes without. A route lacks forecast when more than 10% of its miles are Unknown (coverage under 90%).
3. Fewer No Travel miles (compared to 0.1 mi).
4. Fewer Severe miles (0.1 mi).
5. Fewer High miles (0.1 mi).
6. Lower average risk, weighting levels 0 to 4 by miles and ignoring Unknown miles (to 0.01). A route with no known miles sorts last.
7. Shorter drive time.
8. Route letter, only so that full ties are stable.

Rules 4 to 7 are the spec's order, applied strictly. A lower average risk wins even when the difference is small and the route is much longer. In one live Chicago to Denver run, Route C (21 h 13 min, average 0.04) beat Route A (15 h 46 min, average 0.10), with no High, Severe or No Travel miles on either. Rules 1 to 3 come first because No Travel means the truck should not drive that stretch, and a route without enough forecast cannot be judged.

Special cases:

- **No safe route.** If every route has No Travel miles, nothing is recommended and the banner says to not depart at this time.
- **Not enough forecast.** If the best route has under 90% coverage, nothing is recommended.
- The reason text names the first rule that separates the best route from the runner-up, for example `Route B: 0 Severe mi vs 10 on Route A, 1 h longer`.

## Heatmap and time slider

- **Grid.** Cells within 30 mi of any route. Spacing starts at 20 mi and grows by 25% until there are at most 250 cells.
- **Frames.** 49 hourly frames: hour 0 is the departure hour (floored to the UTC hour) and hour 48 is two days later. Each cell is classified with the same risk rules and the same load as the plan, so the map and the route risk agree.
- **One request per plan.** `GET /api/heatmap` returns all frames in one response, and the browser fetches it once per plan. Moving the slider changes the frame index in the browser. It makes no requests.
- Each route also carries a `truck_track`: where the truck is at each frame, from the route's time anchors.

## Storm demo

The demo replays **Winter Storm Elliott**. The weather is real, recorded from Open-Meteo's Historical Forecast API for 22 Dec 2022 00:00 UTC to 25 Dec 2022 07:00 UTC (80 hours) on a 0.5 degree grid along the corridor. The route is a recorded TomTom response for Chicago, IL to Denver, CO.

Only the timestamps are shifted: the first recorded hour is moved to your departure hour. Load weight and checkpoint interval still re-score live. The demo needs no routing or weather key and makes no outside calls. Send `"demo": true` to `POST /api/plan`, or use the demo option in the trip panel.

## Running locally

Needs Python 3.13, Node 26 and **PostgreSQL**. The app does not run on SQLite.

### Backend

```
cd backend
createdb weather_routing          # or create the database in pgAdmin
python -m venv .venv
.venv/Scripts/activate            # macOS and Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env              # then fill in the values below
python manage.py migrate
python manage.py createcachetable # only needed when DJANGO_CACHE=db
python manage.py runserver        # http://localhost:8000
```

The database user needs the `CREATEDB` privilege, because the tests create `test_weather_routing`.

| Variable | Meaning |
|---|---|
| `DATABASE_URL` | Required. `postgres://USER:PASSWORD@localhost:5432/weather_routing` |
| `ROUTING_API_KEY` | TomTom key, used for routing and place search. Not needed for the demo. |
| `DJANGO_SECRET_KEY` | Required unless `DJANGO_DEBUG` is true. |
| `DJANGO_DEBUG` | `true` for local work. |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hosts. Default `localhost,127.0.0.1`. |
| `CORS_ALLOWED_ORIGINS` | Comma-separated origins of the frontend. Default `http://localhost:5173`. |
| `DJANGO_CACHE` | Empty uses a per-process memory cache. `redis` shares it between server instances (needs `REDIS_URL`). `db` shares it through PostgreSQL (run `createcachetable`). |
| `REDIS_URL` | Only with `DJANGO_CACHE=redis`. Must be `rediss://` (TLS) unless `DJANGO_DEBUG` is true. |

Open-Meteo needs no key.

### Frontend

```
cd frontend
npm install
cp .env.example .env
npm run dev                       # http://localhost:5173
```

| Variable | Meaning |
|---|---|
| `VITE_API_BASE_URL` | Backend API root, for example `http://localhost:8000/api` |

## Deploying

Both halves run as free Vercel (Hobby) projects from this repository. The database is a free Neon PostgreSQL.

**Backend project, root directory `backend`.**

- Vercel finds `manage.py` and builds Django into one function from `config.wsgi.application`. It installs `requirements.txt` on Python 3.13 (`.python-version`) and runs `collectstatic`.
- There is no `pyproject.toml`: Vercel would read it as the dependency list instead of `requirements.txt`. Ruff and pytest settings live in `ruff.toml` and `pytest.ini`.
- `vercel.json` runs `python manage.py migrate --noinput` as the build command and pins the function to `iad1` (Washington, D.C.). The build imports the settings, so `DATABASE_URL` and `DJANGO_SECRET_KEY` must be set for every environment that builds (Production, and Preview if used). A preview build migrates the same database.
- The project's own domains (`VERCEL_PROJECT_PRODUCTION_URL`, `VERCEL_URL`) are added to the allowed hosts automatically.
- Environment variables to set in the project:
  - `DATABASE_URL`: the Neon connection string, with `sslmode=require`. The pooled (`-pooler`) host works too: the app turns off server-side cursors for it, which PgBouncer cannot keep.
  - `ROUTING_API_KEY`
  - `DJANGO_SECRET_KEY`: a long random value.
  - `CORS_ALLOWED_ORIGINS`: the frontend URL.
  - `DJANGO_NUM_PROXIES=1`. Vercel replaces `X-Forwarded-For` with the client's address, and the rate limiter reads it from there.
  - `DJANGO_CACHE=redis` and `REDIS_URL`: a free Upstash Redis database in Washington, D.C. (`iad1`), next to the function, with eviction on. Creating it from the project's Storage tab sets `REDIS_URL`.
- **Shared cache.** Vercel runs several function instances, and each starts empty. With Redis, weather, routes, place searches, heatmaps and rate-limit counts are shared: a forecast fetched once serves every instance for 30 minutes, which keeps Open-Meteo calls down. Each deployment uses its own keys (`weather-routing:<deployment id>`), because cached values are Python objects that newer code might read wrongly.
- **If Redis fails**, the request still works. A read counts as a miss and a write is skipped, with a one-line warning in the log. Timeouts are 1 s to connect and 2 s per command, and only a dropped connection is retried, so the failing call costs about 2 s. The instance then leaves Redis alone for 30 seconds, so the rest of the request and the next ones do not wait at all. During that time rate limits are not enforced. A malformed `REDIS_URL` stops the server at startup instead.
- Upstash's free plan allows 500,000 commands and 10 GB of traffic a month. A new long plan with its heatmap writes about 600 weather cells; a repeated one is a few reads. Past the limit, Upstash rejects commands and the app runs as if Redis were down.

**Why not Render.** Open-Meteo's free limit counts calls per IP address. On Render's free plan many apps share a few outgoing addresses per region. In Oregon, Ohio and Frankfurt the daily limit was already used up before this app's first request, so every checkpoint came back Unknown. The same request from a Vercel function got its forecast. That was observed on 14 Dec 2026, not guaranteed: Vercel's free plan also sends traffic from shared, changing addresses, so a busy address could hit the same limit.

**Frontend project, root directory `frontend`.** Use the Vite preset (build `npm run build`, output `dist`). Set `VITE_API_BASE_URL` to the backend URL plus `/api`. Then add the frontend URL to `CORS_ALLOWED_ORIGINS` on the backend and redeploy it.

## Tests

Backend (pytest, with recorded API responses, no network):

- risk rules: every threshold edge, both sides of each load limit, missing and bad data
- ranking: the spec's order, tie rounding, no safe route, insufficient forecast
- geometry and checkpoints, ETA interpolation (including a daylight saving change), routing and weather clients (retries, timeouts, errors), the plan pipeline, the heatmap, the API validation and error bodies, the storm demo

Frontend (vitest): API response checks, forms and validation, route cards, banner, map data, heatmap decoding, forecast formatting.

End-to-end tests in Chrome run six scenarios against the running app: the happy path, switching the interval, a heavier load flipping the risk (demo), the slider making no API requests, an API failure with Retry, and form validation. A layout check runs at 1366×768 and at 1440 px wide. Results, timings, the network log and screenshots are in [docs/qa/e2e-results.md](docs/qa/e2e-results.md).

```
cd backend && ruff check . && ruff format --check . && pytest
cd frontend && npm run lint && npm run typecheck && npm run format:check && npm run test && npm run build
```

Counts: 521 backend tests, 139 frontend tests in 16 files, and 6 end-to-end scenarios in Chrome, plus the layout check.

## Assumptions and known limits

- **65 mph cap.** TomTom's truck travel times are capped with `vehicleMaxSpeed=105` km/h. This is a choice, not a TomTom default.
- **Forecast hour.** A checkpoint uses the forecast row for the hour ending at or after its ETA. A truck arriving at 10:20 uses the 11:00 row, which covers 10:00 to 11:00.
- **Sparse time anchors.** TomTom gives a drive time at each guidance point, which can be far apart on a highway. The ETA is linear between them.
- **Detours.** When TomTom returns fewer than 3 routes, detours go through via points and may differ from what a driver would choose.
- **Time zones.** The departure field is in the browser's time zone and is sent as UTC. Checkpoint times are shown in each place's own time zone.
- **Forecast range.** The plan and heatmap cover 48 hours from the departure hour. A checkpoint reached later has no forecast and is Unknown.
- **Weather cells.** Weather is fetched per 0.25 degree grid cell and shared between checkpoints, the heatmap and later requests. A checkpoint's forecast point can be up to about 12 mi from the checkpoint. At the 10 mi interval, neighbouring checkpoints often fall in the same cell. Each still uses the forecast hour at its own ETA, but they share one location's forecast. On the demo trip, 355 checkpoints use 249 locations. A checkpoint's time zone also comes from its cell, so near a time-zone line its ETA may be shown in the neighbouring zone. The time itself is correct, and the zone is always labelled.
- **Heatmap size.** The heatmap shows at most 250 cells within 30 mi of the routes, with wider spacing on long trips.
- **Open-Meteo quota.** The free tier allows 600 calls a minute, 5,000 an hour and 10,000 a day. Their docs don't say how a multi-location request is counted, so the app assumes each location counts as one call. It caches for 30 minutes and sends at most 100 locations per request. The limit is counted per IP address, so a host whose outgoing address is shared by many apps can run out before this app asks (see Deploying). If the limit is hit, the affected checkpoints show Unknown, the plan carries a note asking the user to try again later, and the server log records which limit Open-Meteo named. A heatmap with missing cells is not cached, so a retry fills it in. The app does not guess missing weather.
- **Departure window.** A departure up to 15 minutes in the past is treated as now. A departure up to 7 days ahead is accepted.
- **Free-tier cold start.** After idle time the first request starts a new function instance, and the free Neon database may need a moment to wake up, so it takes longer.
- **US only.** Place search is limited to the US, and there is no handling for crossing the antimeridian.
- **Route shapes.** The map draws a simplified copy of each route (0.03 mi tolerance). Checkpoints use the full geometry.
- Rate limits: plan 30 per minute, heatmap 30 per minute, geocode 60 per minute. With Redis they are shared by all server instances; with the memory cache each instance counts on its own.

### Known issues

- The memory and database caches limit the number of entries, not their size. Redis has no entry limit; every key expires on its own.
- Only the backend's production and per-deployment Vercel domains are allowed hosts. Its branch aliases return 400 unless they are added to `DJANGO_ALLOWED_HOSTS`.
- The "at least 1 mi apart" error is styled differently from the other field errors.
- Slider hour 0 is the departure hour rounded down, so an 08:30 departure shows 08:00.
- A first (cold) live plan takes about 9 s locally. Repeat plans take under 3 s.
- A coast-to-coast plan at the 10 mi interval needs about 680 forecast locations with its heatmap. That is more than the free tier's 600 per minute, so the heatmap may come back with gaps and a note. Retrying a minute later fills them in.

## API

All bodies are JSON. Errors are `{"error": "message"}`, plus `"fields"` for validation errors.

### `POST /api/plan`

```json
{
  "origin": { "label": "Chicago, IL", "lat": 41.8781, "lon": -87.6298 },
  "destination": { "label": "Denver, CO", "lat": 39.7392, "lon": -104.9903 },
  "departure_utc": "2026-12-15T14:00:00Z",
  "load_lb": 35000,
  "interval_mi": 25,
  "demo": false
}
```

`departure_utc` needs a time zone. `load_lb` is an integer from 0 to 80,000. `interval_mi` is 10, 25 or 50. The destination must be at least 1 mi from the origin. `demo` is optional and ignores the places.

Response (shortened):

```json
{
  "plan_id": "2d5f...",
  "departure_utc": "2026-12-15T14:00:00Z",
  "load_lb": 35000,
  "interval_mi": 25,
  "demo": false,
  "heatmap_start_utc": "2026-12-15T14:00:00Z",
  "routes": [
    {
      "id": "A",
      "distance_mi": 1005.6,
      "duration_s": 56163,
      "geometry": [[-87.6298, 41.8781]],
      "stretches": [{ "level": "Low", "path": [[-87.6298, 41.8781]] }],
      "truck_track": [[-87.6298, 41.8781], null],
      "summary": { "low_mi": 0, "moderate_mi": 0, "high_mi": 0, "severe_mi": 0,
                   "no_travel_mi": 0, "unknown_mi": 0, "avg_risk": 0.0,
                   "worst": "Low", "coverage": 1.0 },
      "checkpoints": [
        { "index": 0, "mile": 0.0, "lat": 41.8781, "lon": -87.6298,
          "eta_utc": "2026-12-15T14:00:00Z", "tz": "America/Chicago",
          "weather": { "gust_mph": 12.4, "wind_mph": 7.1, "rain_in_hr": 0.0, "snow_in_hr": 0.0 },
          "levels": { "wind": "Low", "rain": "Low", "snow": "Low", "overall": "Low" },
          "incomplete": false, "reason": "Gust 12.4 mph: Low" }
      ]
    }
  ],
  "recommendation": {
    "recommended_id": "B",
    "ranked_ids": ["B", "A", "C"],
    "reason": "Route B: 0 Severe mi vs 10 on Route A, 1 h longer",
    "no_safe_route": false,
    "insufficient_forecast": false
  },
  "notes": []
}
```

`geometry` and `path` points are `[lon, lat]`. `truck_track` has one point per heatmap frame, and `null` after arrival. `weather` is `null` for an Unknown checkpoint.

Status codes: 400 invalid request, 422 no truck route, 429 rate limit, 502 routing service unavailable, 500 anything else.

### `GET /api/heatmap?plan_id=<plan_id>`

Returns the frames for a plan made earlier. Values are flat lists indexed `cell * hours + hour`, and `-1` means no data.

```json
{
  "plan_id": "2d5f...",
  "start_utc": "2026-12-15T14:00:00Z",
  "hours": 49,
  "spacing_mi": 20.0,
  "cells": { "lat": [41.88], "lon": [-87.63] },
  "values": { "risk": [0], "gust": [12], "rain": [0], "snow": [0] }
}
```

`risk` is the level number 0 (Low) to 4 (No Travel). `gust` is mph rounded to a whole number. `rain` and `snow` are in/hr times 100. An unknown or malformed `plan_id` gives 404.

### `GET /api/geocode?q=<text>`

Up to 5 US places. A query under 3 characters returns `[]` without a call. Results are cached for 24 hours.

```json
[{ "label": "Chicago, IL", "lat": 41.883229, "lon": -87.632398 }]
```

### `GET /api/health`

```json
{ "status": "ok" }
```
