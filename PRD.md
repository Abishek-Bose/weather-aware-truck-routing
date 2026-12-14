# Weather-Aware Truck Routing — PRD

**Status:** Draft v2 · **Date:** 14 Dec 2026 · **Timebox:** 4 days, 16 working hours
**Related:** [ROADMAP.md](ROADMAP.md) · [Architecture board (FigJam)](https://www.figma.com/board/NYLJ5dnjT9qdJO6pErYt1I/) · [Architecture diagram](docs/images/architecture.png)

![System architecture: browser, Django layers, external APIs](docs/images/architecture.png)

---

## Contents

1. [Overview](#1-overview)
2. [Users and scenarios](#2-users-and-scenarios)
3. [Functional requirements](#3-functional-requirements)
4. [Risk and recommendation rules](#4-risk-and-recommendation-rules)
5. [UX and UI design](#5-ux-and-ui-design)
6. [Technical design](#6-technical-design)
7. [Non-functional requirements](#7-non-functional-requirements)
8. [QA and test plan](#8-qa-and-test-plan)
9. [Delivery plan](#9-delivery-plan)

---

## 1. Overview

We are building a React + Django web app that recommends the safest truck route by checking the forecast where the truck will be, at the time it gets there. It is the Spotter AI full-stack take-home: at most 4 days and 16 working hours, graded 40% on routing, weather and risk logic and 40% on map and heatmap smoothness.

### Problem

Drivers and dispatchers usually pick a route by drive time alone. Wind, rain and snow change hour by hour along a long trip, and a heavy load makes wind more dangerous. Checking the weather at departure time is wrong for a checkpoint the truck reaches six hours later.

### Goals

1. Return 3 route options for any drivable origin and destination.
2. Score weather risk at checkpoints every 10, 25 or 50 miles, using the forecast at each checkpoint's ETA.
3. Apply the spec's risk and load rules exactly, and recommend one route with a plain-language reason.
4. Show routes, checkpoints, risk levels and ETAs on a map, plus a corridor heatmap with a smooth 0–48 h slider.

### Success measures

| Measure | Target |
| --- | --- |
| Risk-rule boundary tests | 100% pass, every threshold edge covered |
| Ranking tests against the spec's order | 100% pass |
| Time until routes are on screen | under 3 s with a warm cache, under 8 s cold |
| Heatmap slider | 60 fps with 4× CPU slowdown, zero API calls while dragging |
| Hosted app | loads on the first try, no server cold start |

### Non-goals

- Building a routing engine or using live traffic
- Hours-of-service break planning (ETAs assume continuous driving)
- User accounts, saved trip history, multi-stop trips, a native mobile app

### How the grade maps to this PRD

| Grading criterion | Weight | Covered in |
| --- | --- | --- |
| Routes, weather, risk and recommendation logic | 40% | §3 Functional requirements, §4 Risk rules, §8 QA |
| UI, map and heatmap smoothness and performance | 40% | §5 UX and UI design, §7 Non-functional requirements |
| Code quality | 15% | §6 Technical design, §8 QA |
| Documentation and walkthrough | 5% | §9 Delivery plan, [ROADMAP.md](ROADMAP.md) |

---

## 2. Users and scenarios

The app serves one main user: a driver or dispatcher planning a single trip on a laptop before departure. Spotter reviewers matter just as much. They will try edge cases, drag the slider and read the code.

| User | Context | What they need |
| --- | --- | --- |
| Driver or dispatcher | Plans one trip before leaving; knows the load weight; not a weather expert | A clear pick, a reason in plain words, and where the danger is |
| Spotter reviewer | Tests the hosted app for 10–15 minutes; may hit calm weather | Risk logic they can see on demand, a smooth map, no broken states |

### User stories

| ID | As a… | I want to… | So that… | Priority |
| --- | --- | --- | --- | --- |
| US-1 | driver | enter origin, destination, departure time and load weight | I get 3 route options | Must |
| US-2 | driver | see which route is recommended and why | I can decide in seconds | Must |
| US-3 | driver | open any checkpoint and see ETA, wind, gust, rain, snow, level and reason | I know where and when the danger is | Must |
| US-4 | driver | choose a 10, 25 or 50 mile sampling interval | I trade detail for speed | Must |
| US-5 | driver | compare routes on distance, drive time and Severe and High miles | I can override the pick knowingly | Must |
| US-6 | driver | be warned when a route, or every route, has No Travel conditions | I delay instead of driving into it | Must |
| US-7 | driver | drag a 0–48 h slider over a corridor heatmap | I see the weather move across my trip | Must |
| US-8 | driver | see where my truck will be at the slider's hour | I connect the forecast to my own position | Must |
| US-9 | reviewer | load a demo with recorded severe weather | I can see the risk rules working on a calm day | Should |
| US-10 | driver | share a link to a plan | a dispatcher sees the same result | Could (out of scope) |

### Main journey

1. The driver lands on one screen: a trip panel on the left, a US map, and a "Try the winter storm demo" link.
2. They type the origin and pick a suggestion, then the destination. Departure defaults to the next full hour and the interval to 25 mi; they enter the load weight.
3. They click **Find routes**. Skeleton cards appear and a status line reports progress.
4. Three routes draw on the map, coloured by risk. The recommended route sits on top with a "Recommended" badge and a one-line reason.
5. They hover a card to highlight its route, and click a checkpoint to read its ETA and weather.
6. The heatmap loads underneath. They drag or play the slider; a truck marker moves along each route.
7. They change the load weight or departure time and run it again to compare.

---

## 3. Functional requirements

Sixteen requirements cover the spec. Each one has acceptance criteria that QA tests directly. "Must" items ship in v1; "Should" items ship if the timebox allows.

### Trip input

| ID | Requirement | Acceptance criteria | Priority |
| --- | --- | --- | --- |
| FR-1 | Origin and destination with autocomplete | Suggestions appear after 3 characters, debounced 300 ms; the user must pick a suggestion; origin and destination at least 1 mi apart | Must |
| FR-2 | Departure date and time | Local picker, default = next full hour; allowed range now minus 15 min to now plus 7 days; sent to the API as UTC ISO-8601 | Must |
| FR-3 | Load weight | Whole pounds, 0 to 80,000; inline error outside that range; no request sent while invalid. Risk rules use the load; the routing API gets gross weight (§4) | Must |
| FR-4 | Sampling interval | 10, 25 or 50 mi, default 25; changing it re-runs the plan and reuses cached routes | Must |

### Routes, checkpoints and weather

| ID | Requirement | Acceptance criteria | Priority |
| --- | --- | --- | --- |
| FR-5 | Three route options | 3 distinct routes from the routing API; if it returns fewer, add via-point detours; routes sharing over 90% of their distance count as duplicates; if still fewer than 3, show what exists with "Only 2 distinct routes found" | Must |
| FR-6 | Checkpoints | Placed every N mi along the route geometry from mile 0, plus one at the destination; an interval mark within 0.5 mi of the destination is dropped, so no two markers stack at the end; mile markers are scaled to the routing API's distance; each has a mile marker, coordinates and ETA | Must |
| FR-7 | ETA at each checkpoint | Departure plus the routing API's cumulative travel time to that point, interpolated within a segment; never distance times a constant speed | Must |
| FR-8 | Weather at ETA | Gust, rain, showers and snowfall come from the first hourly row at or after the ETA, because each row covers the hour before its timestamp (ETA 14:20 uses the 15:00 row, covering 14:00–15:00); sustained wind uses the nearest hour; wind in mph, rain and snowfall in in/hr; an ETA past the forecast horizon gives Unknown | Must |

### Risk and recommendation

| ID | Requirement | Acceptance criteria | Priority |
| --- | --- | --- | --- |
| FR-9 | Checkpoint risk level | Applies §4 exactly; returns the overall level, each factor's level, and a reason such as "Gust 47 mph with 35,000 lb load: No Travel" | Must |
| FR-10 | Route summary | Distance (mi), drive time, miles at each level, distance-weighted average risk, worst level, No Travel flag | Must |
| FR-11 | Recommendation | Ranked in the §4 order; at most one route gets "Recommended" with a reason comparing it to the runner-up; a recommended route never has No Travel miles and has a forecast for at least 90% of its miles; if every route has No Travel miles, a "Do not depart at this time" banner replaces the badge; if no route qualifies for lack of forecast, a "Not enough forecast to recommend a route" banner replaces it | Must |

### Map and heatmap

| ID | Requirement | Acceptance criteria | Priority |
| --- | --- | --- | --- |
| FR-12 | Routes on the map | All 3 drawn, and every route keeps its risk colours (the spec asks for all routes and risk levels on the map); each stretch coloured by its checkpoint's level; every line has an outline so it stays visible over the heatmap and basemap; letter labels (A, B, C) along each line so overlapping routes can be told apart; recommended route on top and thicker; selecting a card highlights its route and fits the map to it | Must |
| FR-13 | Checkpoint popup | Every checkpoint drawn on every route; at low zoom Low dots are drawn smaller, never hidden; on hover or click: mile, ETA in local time with time zone, wind and gust, rain, snow, level, reason | Must |
| FR-14 | Corridor heatmap | Grid of cells about 20 mi apart within 30 mi of any route, at most 500 cells (spacing widens on longer trips); 49 hourly frames from the departure hour (0–48 h); drawn at 40–50% opacity; metric toggle for risk, wind, rain and snow; legend matches the colours; no API request while dragging | Must |
| FR-15 | Slider and truck position | 1 h steps with play and pause; label reads "Shading: weather at Tue 14:00 CST", while the route legend reads "Route colours: weather when the truck gets there"; a truck marker on each route at the slider's hour, "Arrived" after arrival | Must |
| FR-16 | Demo and error states | "Winter storm demo" runs a fixed trip from recorded routing and weather responses, with timestamps shifted so hour 0 is the chosen departure; the recorded weather covers the checkpoints at all three intervals and the heatmap grid; load weight and interval changes re-score live; a visible "Demo data" badge; clear messages and a Retry button for geocoding failure, no drivable route, API timeout and weather rate limits | Should (demo), Must (errors) |

---

## 4. Risk and recommendation rules

Each checkpoint takes the worst of its wind, rain and snow levels after the load rules are applied. Routes are ranked strictly in the spec's order, with No Travel miles checked first. Each range includes its lower bound and excludes its upper bound, except where the spec uses ">".

### Thresholds

| Factor | Low | Moderate | High | Severe | No Travel |
| --- | --- | --- | --- | --- | --- |
| Wind gust (mph) | under 25 | 25 to under 35 | 35 to under 45 | 45 to under 55 | 55 or more |
| Rain (in/hr) | under 0.10 | 0.10 to under 0.25 | 0.25 to under 0.50 | 0.50 to 1.00 | over 1.00 |
| Snow (in/hr) | under 0.5 | 0.5 to under 1.0 | 1.0 to under 2.0 | 2.0 to 3.0 | over 3.0 |

### Load rules (wind only)

| Wind gust | Load weight | Wind level |
| --- | --- | --- |
| 55 mph or more | any | No Travel |
| 45 to under 55 mph | over 30,000 lb | No Travel |
| 45 to under 55 mph | 30,000 lb or less | Severe |
| 35 to under 45 mph | over 40,000 lb | Severe |
| 35 to under 45 mph | 40,000 lb or less | High |

### Scoring a route

Levels score Low 0, Moderate 1, High 2, Severe 3, No Travel 4. Each checkpoint owns the road from halfway back to the previous checkpoint to halfway on to the next. Those miles add up to the route's Severe, High and No Travel miles.

```math
\text{average risk} = \frac{\sum_i \text{score}_i \cdot \text{miles}_i}{\sum_i \text{miles}_i}
```

Unknown checkpoints are left out of the average and counted separately; the card shows, for example, "12 mi without forecast".

### Ranking order

The first three checks are our additions: the spec's list starts at Severe miles and says nothing about missing forecasts.

1. Any No Travel miles at all: a route with none ranks above every route with some
2. Forecast coverage: a route with a forecast for at least 90% of its miles ranks above one without
3. Fewest No Travel miles
4. Fewest Severe miles
5. Fewest High miles
6. Lowest average risk
7. Shortest drive time

Only a route that passes checks 1 and 2 can be recommended, so missing weather never counts as safe weather. If every route has No Travel miles, the banner reads "Do not depart at this time". If every route without No Travel miles lacks a forecast for over 10% of its miles, no route is recommended and the banner reads "Not enough forecast to recommend a route".

Ties compare miles rounded to 0.1 mi and average risk rounded to 0.01. The reason line names the deciding rule, for example "Route B: 0 Severe mi vs 42 on Route A, 38 min longer".

### Decisions where the spec is silent

| Decision | Reason |
| --- | --- |
| Wind is classified on gusts; sustained wind is shown beside it | Gusts tip high-sided trailers, so this is the safer reading |
| Rain = rain + showers, not total precipitation | Total precipitation also counts melted snow |
| Snow = snowfall depth per hour | The spec's 0.5–3 in/hr thresholds match depth, not water content |
| No forecast at all gives Unknown; a missing factor uses the worst known factor and is flagged "incomplete" | Treating missing data as Low would hide risk |
| A route missing forecast for over 10% of its miles can't be recommended | Unknown miles would otherwise count as zero risk miles, and a route we know least about could win |
| All calculations in UTC; times shown in the checkpoint's local zone | Long trips cross time zones |
| ETAs assume continuous driving | Hours-of-service breaks are out of scope; noted in the README |
| Gust, rain and snow use the first hourly row at or after the ETA | Open-Meteo gives these as the maximum or sum over the hour before each timestamp, so that row covers the hour the truck is there |
| The routing API gets gross weight: load + 35,000 lb for an empty tractor-trailer, capped at 80,000 lb, sent in kg | Truck routing restricts roads by vehicle weight; the spec's risk rules are about the load, so they keep using the load |

---

## 5. UX and UI design

Everything sits on one screen: a trip panel on the left, a full-height map, and a forecast bar along the bottom. A driver sees the recommendation, the risky stretches and the slider without scrolling on a 1366 × 768 laptop.

![Screen layout: trip panel, map, forecast bar](docs/images/screen-layout.png)

The recommended route uses the accent colour everywhere it appears: banner, card and map line. Dragging the slider recolours the heatmap without a network call.

### Components

| Component | Contents | Behaviour |
| --- | --- | --- |
| Trip panel (left, 380 px) | Origin, destination, departure, load weight, interval, Find routes button | Collapses to a one-line summary after search; Edit reopens it |
| Route cards | Letter A/B/C, distance, drive time, Severe and High miles, average risk, a stacked bar of miles per level | Hover highlights the route on the map and back; click selects it and fits the map |
| Recommendation banner | "Recommended: Route B" plus the reason line | Turns red "Do not depart at this time" when every route has No Travel miles; turns grey "Not enough forecast to recommend a route" when no route has enough forecast |
| Map | Light basemap, all routes coloured per stretch with an outline and letter labels, checkpoint dots, truck markers, heatmap at 40–50% opacity | Recommended route drawn on top; other routes at 60% opacity until hovered, still in their risk colours; Low dots smaller at low zoom |
| Checkpoint popup | Mile, ETA with time zone, gust and sustained wind, rain, snow, level chip, reason | Opens on hover, stays pinned on click, closes with Esc |
| Forecast bar (bottom) | Play and pause, 0–48 h slider, label "Shading: weather at Tue 14:00 CST", metric toggle, colour legend | Recolours the heatmap instantly; arrow keys ±1 h, Shift+arrow ±6 h, Space plays |

The map shows two times at once: route colours are the weather when the truck reaches each stretch, and the heatmap is the weather everywhere at the slider's hour. The two labels and the truck markers keep them apart.

### States

| State | What the user sees |
| --- | --- |
| Empty | Map of the US, the trip form, and a "Try the winter storm demo" link |
| Loading | Skeleton cards and a status line: "Finding routes", then "Checking weather at N checkpoints" |
| Success | 3 cards, routes on the map, heatmap fades in after the routes |
| Partial data | Grey Unknown checkpoints and a card note such as "12 mi without forecast" |
| No safe route | Red banner, every card shows its No Travel miles, no Recommended badge |
| Not enough forecast | Grey banner, every card shows its miles without forecast, no Recommended badge, Retry button |
| Fewer than 3 routes | Cards for the routes found and a note explaining why |
| Error | Inline message saying what failed, and a Retry button; the form keeps its values |
| Demo | Purple "Demo data" badge pinned beside the title until the user leaves the demo |

### Visual language

| Level | Colour | Also shown by |
| --- | --- | --- |
| Low | green `#16A34A` | "Low" text in chips |
| Moderate | yellow `#CA8A04` | text |
| High | orange `#EA580C` | text and a single-ring dot |
| Severe | red `#DC2626` | text and a double-ring dot |
| No Travel | purple `#7E22CE` | text and an × in the dot |
| Unknown | grey `#94A3B8` | dashed line |

Colour never carries meaning alone: every level also has a word and a marker shape. Routes are named by letter (A, B, C) so cards, map labels and the reason line match. Numbers use tabular figures so columns line up.

### Accessibility

- WCAG 2.1 AA contrast on text and chips, visible focus rings, every input labelled
- Results announced through an aria-live region: "3 routes found, Route B recommended"
- Slider exposes `aria-valuetext` such as "Tue 14:00 CST, 6 hours after departure"
- Below 1024 px wide, the trip panel becomes a bottom sheet (Should)

---

## 6. Technical design

Django owns every external call and all of the risk logic; React only renders what the API returns. API keys never reach the browser, and the core logic is plain Python that tests can run without the network.

**Architecture:** [FigJam board](https://www.figma.com/board/NYLJ5dnjT9qdJO6pErYt1I/) (full detail: layers, pipeline, risk rules, delivery) · [diagram image](docs/images/architecture.png)

```mermaid
flowchart LR
  subgraph Browser["Browser · React + TypeScript (Vercel)"]
    TP["Trip panel"] --> AC["API client<br/>TanStack Query"]
    AC --> MAP["Map + heatmap<br/>MapLibre + deck.gl"]
    AC --> CARDS["Route cards + banner"]
  end
  subgraph Backend["Django + DRF (Render / Railway)"]
    API["API layer<br/>/plan · /heatmap · /geocode"] --> PIPE["plan_pipeline<br/>validate · sample · ETA"]
    PIPE --> ADP["Adapters<br/>routing_client · weather_client"]
    PIPE --> CORE["risk.py + recommend.py"]
    ADP <--> CACHE[("Django cache<br/>database table")]
    API --> DB[("Postgres<br/>plan snapshots")]
  end
  subgraph External["External APIs · keys server-side"]
    ROUTE["Routing API<br/>TomTom / HERE truck"]
    GEO["Geocoding API"]
    METEO["Open-Meteo forecast"]
  end
  AC <-->|"HTTPS · JSON"| API
  ADP --> ROUTE
  ADP --> GEO
  ADP --> METEO
  MAP -.->|"vector tiles"| TILES["Basemap tiles<br/>OpenFreeMap / Carto"]
  classDef core fill:#FEF9C3,stroke:#CA8A04,stroke-width:2px;
  class CORE core;
```

The browser talks only to Django; map tiles are the one exception and load straight from the tile provider. The highlighted box holds the spec's rules and is the most heavily tested code.

### Request pipeline (`POST /api/plan`)

1. **Validate** — DRF serializer: places, departure, load, interval
2. **Geocode** — origin and destination to lat/lon (cached 24 h)
3. **Get 3 routes** — truck profile + gross weight in kg; fewer than 3 → via-point detours
4. **Sample checkpoints** — every 10 / 25 / 50 mi along the polyline, plus both endpoints
5. **ETA per checkpoint** — departure + cumulative segment drive time (UTC)
6. **Weather at ETA** — one batched Open-Meteo call; first hourly row at or after each ETA for gust, rain and snow, nearest hour for sustained wind; read-through cache
7. **Classify risk** — gust, rain, snow + load rules; worst level wins
8. **Aggregate** — miles per level, distance-weighted average risk (0–4)
9. **Rank and explain** — No Travel → Severe → High → average risk → time; "Recommended because…"

The heatmap reuses steps 6–7 on a corridor grid for every hour from 0 to 48.

### Stack

| Layer | Choice | Why |
| --- | --- | --- |
| Frontend | React + TypeScript, built with Vite | Typed components, fast builds |
| UI components | Material UI (MUI) with one custom theme | The hiring team's own stack. Accessible Autocomplete, Slider, Alert and Card come built in, and the theme holds the risk colours, spacing and type scale in one place. Components are imported one by one so unused ones stay out of the bundle. The departure time uses a plain `datetime-local` field rather than MUI X date pickers, to keep the bundle small. The slider's change handler updates only the heatmap layer's hour, so dragging never re-renders the cards or the form |
| Map | MapLibre GL JS + deck.gl | WebGL can recolour thousands of heatmap cells per frame. The heatmap is a grid of cells with one precomputed colour array per hour, swapped as the slider moves; not deck.gl's `HeatmapLayer`, which shows how densely points are packed rather than weather values |
| Data fetching | TanStack Query | Caching, request cancellation, loading and error states |
| Backend | Django + Django REST Framework | Required by the spec; serializers validate input |
| HTTP client | httpx with timeouts and one retry | Calls to outside APIs fail fast |
| Cache | Django's database cache when hosted, local memory in development | Reuse weather and geocode answers; one backend instance needs no Redis |
| Database | SQLite locally, Postgres when hosted | Stores plan snapshots only |
| Tests | pytest, Vitest, Chrome | Unit and component tests run in CI; the end-to-end scenarios run in Chrome |

### API contract

| Endpoint | Request | Response | Notes |
| --- | --- | --- | --- |
| `POST /api/plan` | origin and destination (label, lat, lon), `departure_utc`, `load_lb`, `interval_mi`, `demo` flag | `plan_id`, 3 routes with geometry, checkpoints and summary, recommendation (route and reason) or `no_safe_route` | Rate limited to 30 per minute per IP |
| `GET /api/heatmap?plan_id=` | `plan_id` | Grid points, 49 hourly timestamps, integer value arrays per metric | Called after routes render; cached per plan |
| `GET /api/geocode?q=` | Query of 3+ characters | Up to 5 suggestions with label, lat, lon | Cached 24 h; rate limited to 60 per minute per IP |
| `GET /api/health` | none | `{"status": "ok"}` | Uptime pings keep the server warm |

Shape of one route in the plan response (illustrative values):

```json
{
  "id": "B",
  "distance_mi": 1004.2,
  "duration_s": 55320,
  "geometry": "<encoded polyline>",
  "summary": {"no_travel_mi": 0, "severe_mi": 0, "high_mi": 25.0, "avg_risk": 0.41, "unknown_mi": 0},
  "checkpoints": [{
    "mile": 250.0, "lat": 41.13, "lon": -100.77,
    "eta_utc": "2026-12-15T19:00:00Z", "tz": "America/Chicago",
    "weather": {"gust_mph": 38, "wind_mph": 24, "rain_in_hr": 0.02, "snow_in_hr": 0.6},
    "levels": {"wind": "High", "rain": "Low", "snow": "Moderate", "overall": "High"},
    "reason": "Gust 38 mph with 32,000 lb load: High"
  }]
}
```

The heatmap payload stores values as integers in flat arrays (index = point × 49 + hour), so the browser never parses nested objects while the slider moves. At the 500-cell cap that is about 98,000 small integers for all four metrics, well under the 500 KB gzipped target, and one weather request per batch of cells covers all 49 hours.

### External services

| Need | Provider | Notes |
| --- | --- | --- |
| Routing and geocoding | TomTom or HERE, chosen after a day-1 test | Truck mode with vehicle weight in kg, alternative routes, free tier, key in env vars |
| Weather | Open-Meteo forecast API | Free, no key, many points per call; hourly `wind_speed_10m` (value at the timestamp), `wind_gusts_10m` (maximum over the preceding hour), `rain`, `showers` and `snowfall` (sums over the preceding hour); `wind_speed_unit=mph`, `precipitation_unit=inch`, UTC. Snowfall defaults to cm and the docs don't say clearly that the inch setting covers it: confirm in R1.1, else divide by 2.54. Free tier: 600 calls a minute, 5,000 an hour, 10,000 a day, per IP; how a many-location request counts is not documented, so measure it in R1.1 |
| Basemap | OpenFreeMap or Carto vector tiles | Loaded by the browser, no key |

### Caching

| Data | Cache key | Lifetime |
| --- | --- | --- |
| Geocode results | Query text, lowercased | 24 h |
| Routes | Origin, destination, load weight, departure hour | 1 h |
| Weather | Lat and lon rounded to 0.1°, forecast hour | 30 min |
| Heatmap | `plan_id` | 30 min |

### Data model

One table, `PlanSnapshot`: `id` (UUID), `request` (JSON), `response` (JSON), `created_at`. The heatmap endpoint reads the plan's routes from it, and it makes a share link possible later. No personal data is stored.

### Repository layout

```text
/backend
  .env.example       Django settings and routing API key (no real values)
  config/            settings, urls
  routing/
    api/             views, serializers, urls
    services/        plan_pipeline, geo, eta, risk, recommend, heatmap
    clients/         routing_client, weather_client
    tests/           unit and integration tests, recorded API responses
/frontend
  .env.example       API base URL
  src/components/    TripPanel, RouteCards, MapView, ForecastBar
  src/api/           typed fetchers
  src/lib/           colour scale, formatters
/docs/images         architecture, screen layout, roadmap diagrams
/docs/qa             end-to-end test runs in Chrome: steps, screenshots, results
README.md   PRD.md   ROADMAP.md   .github/workflows/ci.yml
```

---

## 7. Non-functional requirements

The slider must hold 60 fps with no network traffic, and routes must appear within 3 seconds on a warm cache; these two targets carry the 40% UI grade. Every target below has a named way to verify it.

| Area | Requirement | Target | Verified by |
| --- | --- | --- | --- |
| Performance | Heatmap slider redraw | 60 fps with 4× CPU slowdown, 0 API requests while dragging | Chrome Performance recording with CPU throttling; Chrome's network log shows zero `/api/` requests (map tiles may still load) |
| Performance | Routes on screen after Find routes | under 3 s warm, under 8 s cold | Timing logs per pipeline step |
| Performance | Heatmap payload | under 500 KB gzipped | Network panel |
| Performance | First load | Largest Contentful Paint under 2.5 s; map code split from the form | Lighthouse on the hosted URL |
| Reliability | Outside API calls | 10 s timeout, 1 retry with backoff; partial weather gives Unknown, not a crash | Integration tests with failing mocks |
| Reliability | Weather quota | One plan stays well inside Open-Meteo's free limits: heatmap capped at 500 cells, weather cached 30 min | Call count logged per plan; measured in R1.1 |
| Reliability | Hosted backend | Always on, no cold start; health endpoint pinged every 10 min | Manual check before submission |
| Security | API keys | Only in backend env vars; never in the repo or the browser bundle | Search of the built bundle for key patterns |
| Security | Abuse | CORS limited to the frontend origin; per IP, 30 plan and 60 geocode requests per minute | DRF throttle tests |
| Security | Input | All fields validated server-side, whatever the browser sends | Serializer tests |
| Privacy | Stored data | No personal data; plan snapshots hold places and times only | Code review |
| Compatibility | Browsers | Latest 2 versions of Chrome, Edge, Firefox, Safari; message shown if WebGL is missing | Manual run in each |
| Accessibility | Standard | WCAG 2.1 AA for contrast, focus and labels; keyboard-only use works | axe scan plus a keyboard-only pass |
| Observability | Logs | One structured log line per plan with step timings and provider status | Log review on the host |

---

## 8. QA and test plan

Unit tests at every threshold edge prove the risk and ranking logic. Six end-to-end scenarios, run in Chrome, prove the UI, and a manual checklist on the hosted app runs before submission. Nothing ships with an open S1 or S2 bug.

### Test levels

| Level | Tool | Scope | Gate |
| --- | --- | --- | --- |
| Backend unit | pytest | risk, load rules, ranking, checkpoint sampling, ETA interpolation, miles per checkpoint | Runs in CI on every push; must pass |
| Backend integration | pytest with recorded API responses | Full `/api/plan` and `/api/heatmap` with routing and weather mocked, including errors and timeouts | Must pass in CI |
| Frontend component | Vitest + React Testing Library | Form validation, route cards, banner states, slider keyboard control | Must pass in CI |
| End-to-end | Chrome, in a new tab, against the local stack with recorded data, then the hosted app; 1366×768 and 1440 px | The 6 scenarios below, each with screenshots and the network log saved to `docs/qa/` | Must pass before deploy |
| Performance | Chrome DevTools, Lighthouse | Slider fps, LCP, payload sizes | Manual, recorded in the README |
| Exploratory | Manual on the hosted URL | Release checklist below | Before the Loom recording |

### Risk boundary cases

| Case | Input | Expected level |
| --- | --- | --- |
| W-01 | Gust 24.9 mph, any load | Low |
| W-02 | Gust 25.0 mph | Moderate |
| W-03 | Gust 34.9 mph | Moderate |
| W-04 | Gust 35.0 mph, 40,000 lb | High |
| W-05 | Gust 35.0 mph, 40,001 lb | Severe |
| W-06 | Gust 44.9 mph, 40,001 lb | Severe |
| W-07 | Gust 45.0 mph, 30,000 lb | Severe |
| W-08 | Gust 45.0 mph, 30,001 lb | No Travel |
| W-09 | Gust 54.9 mph, 0 lb | Severe |
| W-10 | Gust 55.0 mph, 0 lb | No Travel |
| R-01 | Rain 0.09 in/hr | Low |
| R-02 | Rain 0.10 in/hr | Moderate |
| R-03 | Rain 0.25 in/hr | High |
| R-04 | Rain 0.50 in/hr | Severe |
| R-05 | Rain 1.00 in/hr | Severe |
| R-06 | Rain 1.01 in/hr | No Travel |
| S-01 | Snow 0.49 in/hr | Low |
| S-02 | Snow 0.5 in/hr | Moderate |
| S-03 | Snow 1.0 in/hr | High |
| S-04 | Snow 2.0 in/hr | Severe |
| S-05 | Snow 3.0 in/hr | Severe |
| S-06 | Snow 3.01 in/hr | No Travel |
| C-01 | Gust 30 mph and snow 2.5 in/hr | Severe (worst factor wins) |
| C-02 | No forecast for the checkpoint | Unknown |
| C-03 | Gust missing, rain 0.30 in/hr | High, flagged incomplete |

### Weather timing and unit cases

| Case | Input | Expected |
| --- | --- | --- |
| T-01 | ETA 14:20 UTC | Gust, rain and snow from the 15:00 row |
| T-02 | ETA exactly 14:00 UTC | Gust, rain and snow from the 14:00 row |
| T-03 | ETA 14:20 UTC | Sustained wind from the 14:00 row |
| T-04 | ETA beyond the last forecast row | Unknown |
| U-01 | Recorded response with known snowfall | Value in in/hr matches the cm value ÷ 2.54 |
| G-01 | Load 20,000 lb | Routing API gets 55,000 lb = 24,948 kg |
| G-02 | Load 50,000 lb | Routing API gets 80,000 lb (capped) = 36,287 kg |

### Ranking cases

| Case | Routes (No Travel mi / Severe mi / High mi / avg risk / drive time) | Expected pick |
| --- | --- | --- |
| K-01 | A: 0 / 10 / 0 / 1.2 / 5 h; B: 0 / 0 / 50 / 1.8 / 6 h | B: fewer Severe miles beats fewer High miles |
| K-02 | A: 0 / 0 / 20 / 1.0 / 5 h; B: 0 / 0 / 10 / 1.1 / 6 h | B: fewer High miles |
| K-03 | A: 0 / 0 / 10 / 1.1 / 5 h; B: 0 / 0 / 10 / 0.9 / 6 h | B: lower average risk |
| K-04 | A and B equal on risk; A 5 h, B 5.5 h | A: shorter drive time |
| K-05 | A: 5 / 0 / 0 / 0.5 / 5 h; B: 0 / 30 / 0 / 1.5 / 6 h | B: No Travel miles rank first |
| K-06 | Every route has No Travel miles | No Recommended badge; "Do not depart" banner |
| K-07 | A: 0.04 No Travel mi, nothing else; B: 0 / 5 Severe mi | B: any No Travel miles rank last, even below the 0.1 mi rounding |
| K-08 | A: 25 High mi, full forecast; B: 0 risk mi, 40% of miles without forecast | A: B lacks forecast for over 10% of its miles |
| K-09 | A has No Travel miles; B: 0 risk mi, 40% of miles without forecast | No Recommended badge; "Not enough forecast" banner |

### End-to-end scenarios

1. **Happy path.** Chicago to Denver, 25 mi interval: 3 routes, one Recommended badge, every checkpoint popup shows ETA, wind, rain, snow and level.
2. **Interval switch.** 10, 25 and 50 mi: checkpoint count equals (distance − 0.5) ÷ interval, rounded up, plus 1, and at least 2, on each route. The −0.5 drops an interval mark that would sit within 0.5 mi of the destination: 100 mi at 25 gives 5, 100.6 mi gives 6.
3. **Load weight flips risk.** Storm demo at 20,000 lb, then 45,000 lb: a 45–54 mph stretch changes from Severe to No Travel and the recommendation updates.
4. **Slider.** Drag from 0 to 48 h: zero requests to `/api/`, truck markers move, the time label updates every step.
5. **API failure.** Routing mock returns 500: an error message with Retry appears, and Retry succeeds once the mock recovers.
6. **Validation.** Same origin and destination, departure in the past, 90,000 lb: inline errors and no request sent.

### Edge cases

- [ ] Trip shorter than the interval (8 mi at 25 mi): checkpoints at both ends only
- [ ] Trip over 2,000 mi at a 10 mi interval: all checkpoints scored in one batch of weather calls, under 10 s
- [ ] ETAs past 48 h: still scored from the forecast; the heatmap stops at 48 h
- [ ] Trip crossing time zones or a daylight-saving change: local ETAs correct
- [ ] Unroutable point (in a lake): "No drivable route" message
- [ ] Open-Meteo returns a rate-limit error (429) or a 5xx: affected checkpoints show Unknown, a message says weather is partly unavailable, no crash
- [ ] Three routes overlapping on the same interstate: each route still readable by its letter label and outline
- [ ] Storm demo at a 10, 25 and 50 mi interval: every checkpoint has recorded weather
- [ ] Two identical alternatives from the API: removed as duplicates
- [ ] Double-click on Find routes: the first request is cancelled, one result shown
- [ ] Browser without WebGL: a clear fallback message
- [ ] Slow 3G: skeletons show and the layout does not jump

### Bug severity

| Severity | Meaning | Example | Rule |
| --- | --- | --- | --- |
| S1 Blocker | Wrong answer or crash | Wrong risk level, wrong pick, blank screen | Fix before any deploy |
| S2 Major | Core flow degraded | Slider stutters, popup missing ETA | Fix before submission |
| S3 Minor | Works with friction | Unclear error text, slow autocomplete | Fix if time allows |
| S4 Cosmetic | Visual only | 2 px misalignment | Log in the README |

### Release checklist

- [ ] CI green: lint, type check, unit, integration, component tests
- [ ] All 6 end-to-end scenarios pass in Chrome, with screenshots in `docs/qa/`
- [ ] Hosted app opens in a fresh incognito window with no cold start
- [ ] Storm demo shows Severe and No Travel stretches
- [ ] No API key in the repo or the browser bundle
- [ ] README lists every assumption from §4

---

## 9. Delivery plan

The 16 hours run logic first, deploy on day 2, build the UI on day 3, and keep day 4 for hardening, the README and the Loom. Each day ends at a gate; if a gate slips, the cut list below decides what goes. Task-level detail is in [ROADMAP.md](ROADMAP.md).

![Delivery roadmap: 4 days, 16 hours, 4 gates](docs/images/delivery-roadmap.png)

Day 3 gets the most hours because the map and heatmap carry 40% of the grade.

### Cut list (drop from the top if behind)

1. Bottom-sheet layout below 1024 px
2. Metric toggle (keep the risk heatmap only)
3. Postgres when hosted (stay on SQLite)

The truck marker is no longer on this list: it is what connects the route colours to the heatmap's hour.

### Risks

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Routing API returns fewer than 3 routes | Fails a core requirement | Via-point detours; tested on day 1 |
| Free-tier limits or slow key sign-up | Blocks day 2 | Test both providers in the first hour; cache aggressively; recorded fixtures for tests |
| Calm weather on review day | Reviewer sees only green | Winter storm demo from a recorded response |
| Server asleep when the reviewer opens it | First impression fails | Always-on host plus a health ping every 10 min |
| Heatmap stutters | Hurts the 40% UI grade | Pre-computed colour array per hour, integer arrays, WebGL grid of cells, 500-cell cap |
| Weather quota used up by testing and reviewers | Weather turns Unknown on review day | Cell cap, 30 min cache, call count logged per plan, measured in R1.1 |
| Weather read from the wrong hour | Wrong risk levels, an S1 bug | First row at or after the ETA; cases T-01 to T-04 |
| Scope creep past 16 h | Breaks the timebox | Non-goals list, cut list, hours logged per day |

### Open questions

- Gusts or sustained wind for the thresholds? **Chosen:** gusts, stated in the README.
- Should slider hour 0 be departure time or the current time? **Chosen:** departure.
- Should ETAs include hours-of-service breaks? **Chosen:** no, out of scope for v1.

### Definition of done

- [ ] Every Must requirement passes its acceptance criteria on the hosted URL
- [ ] Release checklist in §8 fully ticked
- [ ] Public GitHub repo with README, PRD.md, ROADMAP.md and the architecture link
- [ ] Loom of 5–10 minutes: demo, risk logic walkthrough, trade-offs
- [ ] Submission sent with the repo, hosted app and Loom links
