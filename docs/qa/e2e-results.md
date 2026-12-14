# End-to-end tests in Chrome

**Run 1:** 14 Dec 2026, 19:30–20:15 IST, local stack, live APIs.

## Setup

- **Frontend:**
  - The production build was made with `VITE_API_BASE_URL=http://localhost:8000/api npx vite build` and served by `vite preview` on port 5173.
- **Backend:**
  - Django `runserver` on port 8000.
  - Database: local PostgreSQL 18.
  - Live TomTom routing and Open-Meteo forecasts.
- **Browser:**
  - Chrome on Windows 10 with display scale 125%.
  - The window could not be resized at that scale, so the app ran in a same-origin iframe:
    - 1366×657 CSS px, which is a 1366×768 laptop screen minus the browser toolbars;
    - then 1440×789.
- **Request log:**
  - A small fetch wrapper in the page recorded every `/api` request with its status and duration.
  - The Chrome network panel confirmed the slider and failure runs.

## Results

| # | Scenario | Result |
|---|---|---|
| 1 | Happy path: Chicago, IL → Denver, CO, 35,000 lb, every 25 mi | Pass |
| 2 | Interval switch: 10, 25 and 50 mi | Pass after fix. The first 10 mi run hit the forecast service's rate limit (S1, fixed). |
| 3 | Load flips risk: demo at 20,000 lb, then 45,000 lb | Pass |
| 4 | Slider: 0 → 48 h with no API requests | Pass on requests. The frame rate is below 60 fps (F-E2, open). |
| 5 | API failure, then Retry | Pass |
| 6 | Validation: same place, past departure, 90,000 lb | Pass |
| — | Layout at 1440 px | Pass |

### 1. Happy path

- **Routes:** 3.
  - A: 1,006.3 mi, 15 h 46 min.
  - B: 1,175.5 mi, 18 h 34 min.
  - C: 1,337.9 mi, 21 h 13 min.
- **Recommendation:** one Recommended badge, on Route C. The reason reads "average risk 0.04 vs 0.09 on Route B, 2 h 39 min longer".
- **Checkpoints:** every checkpoint is drawn.
- **Popup:** shows mile, ETA in local time, level, gust, wind, rain and snow. Example: "650.0 mi · Mon 18:43 CST, Moderate, Gust 30.6 mph · Wind 14.5 mph, Rain 0.00 in/hr · Snow 0.00 in/hr".
- **Layout:** the pick, the reason and the route cards fit at 1366×657 without scrolling.
- **Timing, first live request:** plan 8.8 s, heatmap 5.4 s.
- **Screenshots:** `01-happy-path-results.jpg`, `01-happy-path-popup-heatmap.jpg`.

### 2. Interval switch

Checkpoint count = ceil((distance − 0.5) / interval) + 1, with a minimum of 2.

| Interval | Plan time | A | B | C |
|---|---|---|---|---|
| 10 mi | 4.3 s (Retry) | 102 / 102 | 119 / 119 | 135 / 135 |
| 25 mi | 0.86 s | 42 / 42 | 49 / 49 | 55 / 55 |
| 50 mi | 0.67 s | 22 / 22 | 25 / 25 | 28 / 28 |

- Each cell shows the actual count over the formula's count.
- Route B's 25 mi count uses its exact length, 1,175.54 mi. The last checkpoints are at 1,150, 1,175 and 1,175.54 mi.

**S1 found and fixed: forecast rate limit**
- **What happened:** a 25 mi plan, its heatmap and a 10 mi plan ran within about a minute. The third request hit Open-Meteo's per-minute limit.
- **Result:** 245 of 356 checkpoints were Unknown, coverage was 28–32%, and no route was recommended. No note explained why.
- **Evidence:** screenshot `02-interval-10mi-rate-limited-before-fix.jpg`.
- **Fix:**
  - Weather is requested per 0.25° cell, de-duplicated and shared between the plan and the heatmap.
  - The heatmap is capped at 250 cells.
  - A note is shown when weather is partly unavailable.
  - A heatmap with failed cells is not cached.
- **Re-test after the fix:** the same sequence sent 139 + 157 + 89 = 385 forecast locations, where it sent about 990 before. There were no Unknown checkpoints.

### 3. Load flips risk (winter storm demo)

| Load | Route A (No Travel / Severe / High mi) | Route B | Route C | Pick and reason |
|---|---|---|---|---|
| 20,000 lb | 0 / 100 / 450 | 0 / 0 / 525 | 50 / 225 / 425 | B: "0 Severe mi vs 100 on Route A, 2 h 42 min longer" |
| 45,000 lb | 100 / 450 / 0 | 0 / 525 / 0 | 275 / 425 / 0 | B: "0 No Travel mi vs 100 on Route A, 2 h 42 min longer" |

- **No Travel flips:** 13 checkpoints with gusts of 45–54 mph went from Severe to No Travel. Examples:
  - Route A, mile 575: 45.2 mph.
  - Route A, mile 825: 47.4 mph.
  - Route C, mile 775: 49.2 mph.
- **Severe flips:** checkpoints with gusts of 35–44 mph went from High to Severe.
- **Recommendation:** the pick stays on Route B, because it has no gusts of 45 mph or more. The reason updates from Severe miles to No Travel miles.
- **Screenshots:** `03-demo-20000lb.jpg`, `03-demo-45000lb.jpg`.

### 4. Forecast slider

- **API requests:** none while dragging 0 → 24 → 48 h or while stepping with the keyboard. Both the page log and the Chrome network panel showed zero `/api` requests.
- **Label:** updates on every step, for example "Shading: weather at Wed 08:00 CST". The slider's accessible value reads "Wed 08:00 CST, 48 hours after departure".
- **Trucks:** move along each route. At 8 h, trucks A, B and C sit at their positions on the map.
- **Frame timing at 1366×657, demo data:**

| Case | Average frame | p95 | Max |
|---|---|---|---|
| Map idle | 16.7 ms | 17.1 ms | — |
| Dragging at human speed | 18.4 ms (≈ 54 fps) | 33.3 ms | 51.1 ms |
| One hour step per frame (stress) | 22.9 ms (≈ 43 fps) | 33.5 ms | 33.4 ms |

- **Where the time goes:**
  - The slider handler and the React render take 0.4 ms per step.
  - The map's frame callback takes about 18.7 ms, because each step repaints the basemap as well as the layers.
  - The stress run recorded no long animation frames over 50 ms.
- **Status:** finding F-E2 (S3) is open.
- **Screenshots:** `04-slider-24h.jpg`, `04-slider-48h.jpg`, `04-slider-keyboard-8h-trucks.jpg`.

### 5. API failure, then Retry

1. The backend was restarted with an invalid routing key.
2. Find routes returned `POST /api/plan` 502 after 2.0 s.
3. The panel showed "Route service is unavailable, try again" with a Retry button, in an alert region.
4. The backend was restarted with the valid key.
5. Retry returned 200 after 9.9 s with full forecast coverage, and Route C was recommended. The heatmap returned 200 after 2.7 s.

- **Screenshots:** `05-routing-502-error-retry.jpg`, `05-after-retry.jpg`.

### 6. Validation

| Input | Inline error | Requests sent |
|---|---|---|
| Departure 18:00 when the time was 20:15 | "Departure cannot be in the past" | none |
| 90,000 lb | "Load must be 80,000 lb or less" | none |
| Chicago, IL to Chicago, IL | "Origin and destination must be at least 1 mi apart" | only the place-search lookup, no plan request |

- **Find routes:** disabled while any error is shown.
- **Grace window:** a departure up to 15 minutes in the past is accepted on purpose, by both the form and the API. A departure 8 minutes in the past was accepted.
- **Screenshots:** `06-departure-in-past.jpg`, `06-past-and-overweight.jpg`, `06-same-origin-destination.jpg`.

### Layout at 1440×789

- **Visible without page scrolling:** the pick, the reason, all three route cards, the legend and the slider.
- **Panel overflow:** 38 px. Only the "Show checkpoints" link sits below the fold.
- **Screenshots:** `07-1440-top.jpg`, `07-1440-bottom.jpg`.

## Network log (Chrome network panel, scenarios 5, 6 and 1440 px)

| # | Request | Status |
|---|---|---|
| 1 | POST /api/plan (invalid routing key) | 502 |
| 2 | POST /api/plan (Retry) | 200 |
| 3 | GET /api/heatmap?plan_id=d610f0a5… | 200 |
| 4 | POST /api/plan (10 mi) | 200 |
| 5 | GET /api/heatmap?plan_id=79c3b3cd… | 200 |
| 6 | GET /api/geocode?q=Chicago | 200 |
| 7 | GET /api/geocode?q=Denver | 200 |
| 8 | POST /api/plan (25 mi, 22:00 departure) | 200 |
| 9 | GET /api/heatmap?plan_id=4e90b829… | 200 |

## Backend timings from the server log

| Request | Forecast locations fetched | Unknown checkpoints | Time |
|---|---|---|---|
| Plan, 25 mi | 139 | 0 | 9.8 s |
| Heatmap (197 cells) | 157 | — | 2.7 s |
| Plan, 10 mi | 89 | 0 | 2.8 s |
| Heatmap (197 cells) | 0 (cached) | — | 0.3 s |
| Plan, 25 mi, departure moved to 22:00 | 139 | 0 | 9.1 s |
| Heatmap (197 cells) | 157 | — | 2.6 s |

Cold plans take 8.8–9.9 s against an 8 s target. Moving the departure re-fetched weather for the same cells; a fix is in progress.

## Bugs fixed during this run

| ID | Severity | Problem | Fix |
|---|---|---|---|
| Map | S1 | The map showed "WebGL is unavailable" even though WebGL worked: the map library failed to load its worker, and deck.gl could not read the map size. Screenshot `00-webgl-fallback-before-fix.jpg`. | The map library was pinned to version 5. Screenshot `00-map-after-maplibre-fix.jpg`. |
| Weather | S1 | The forecast rate limit left most checkpoints Unknown, with no note (scenario 2). | 0.25° shared weather cells, a 250-cell heatmap cap, notes on partial weather, and failed heatmaps are no longer cached. |

## Run 2: re-test of the UI fixes

**When:** 14 Dec 2026, 20:40–21:00 IST.

**Setup:** the new production build, at 1366×657.

| ID | Check | Result |
|---|---|---|
| F-E1 | Leave demo | Pass. It returns to the empty form and a clean map. Screenshot `10-retest-leave-demo-empty-state.jpg`. |
| F-E2 | Slider frame rate | Pass. One hour step per frame: 48 of 48 frames under 17.5 ms (average 16.6 ms, p95 17.1 ms). 30 steps a second: 96 of 96 frames under 17.5 ms. No API requests. |
| F-E3 | One route legend, compact shading key | Pass. Screenshot `10-retest-demo-after-ui-fixes.jpg`. |
| F-E4 | Hover popup clears on mouse-out | Pass. Screenshots `10-retest-hover-popup.jpg`, `10-retest-popup-cleared-on-mouse-out.jpg`. |
| F-E5 | Lighter Low cells | Pass. |
| F-E6 | Card title on one line | Pass. |
| F-E7, F-E8 | Banner text and notes, partial-heatmap note | Covered by component tests. Not triggered live. |

**How the slider was measured:**
- The map is redrawn on its own canvas, so a slider step now costs about 11.8 ms of frame work instead of 18.7 ms.
- Runs taken while other desktop apps kept the CPU at about 75% dropped to 30–120 ms frames. The same runs on a quiet machine (15% CPU) held 60 fps every time, and the JS heap returned to 59 MB, so nothing leaks.
- The figures above are from the quiet machine.

**New finding:**
- **F-E9 (S3):** the map shading is stronger than its legend. deck.gl applies a gamma of 1/2.2 to layer opacity, so the intended 0.45 is drawn at about 0.70. Screenshots `finding-legend-swatches.png`, `finding-map-shading-stronger-than-legend.png`.
  - **Fix:** the layer is now given `0.45 ** 2.2`, so it is drawn at the 0.45 the legend shows.
  - **Verified** in a new build. The map and legend shades match, and route lines, checkpoints and city names read clearly through the shading. Screenshots `11-retest-shading-matches-legend.jpg`, `11-retest-legend-swatches.png`, `11-retest-map-shading.png`.

**Final gate, 14 Dec 2026:**
- **Backend:** `ruff check` and `ruff format --check` clean; `pytest` 489 passed; no missing migrations.
- **Frontend:** lint, typecheck and format check clean; vitest 139 passed in 16 files; build OK.

**Independent code review of the weather changes:**
- No S1 or S2 issues.
- Two S3s and three S4s are being fixed: a negative-timeout crash path, the one-hour edge in forecast row lookup, a log count, a stale comment, and an added integration test.
- The other S4s are listed in the README.

## Findings from run 1

| ID | Severity | Finding | Status |
|---|---|---|---|
| F-E1 | S2 | After "Leave demo", the storm results stay on screen without the demo label. Screenshot `finding-leave-demo-keeps-results.jpg`. | Fixed, verified in run 2 |
| F-E2 | S3 | Each slider step repaints the basemap: about 54 fps when dragging, 43 fps under stress. | Fixed, verified in run 2 |
| F-E3 | S3 | The route legend appears twice, and the map legend covers the Denver end of the routes at 1366×657. | Fixed, verified in run 2 |
| F-E4 | S3 | The hover popup stays visible after the pointer leaves the map. | Fixed, verified in run 2 |
| F-E5 | S3 | Low heatmap cells are saturated green and dominate the corridor. | Fixed, verified in run 2 |
| F-E6 | S3 | The recommended card title wraps to "Route / A" at 1366 and 1440 px. | Fixed, verified in run 2 |
| F-E7 | S3 | The "Not enough forecast" banner repeats its title as body text and gives no next step. | Fixed, component tests |
| F-E8 | — | The frontend must read the heatmap's new `partial` flag and say when shading is missing. | Fixed, component tests |
| W-1 | S3 | Moving the departure misses the weather cache for the same cells. | Fixed: forecast length rounded to whole days |
| T-1 | S3 | Cold plans take 8.8–9.9 s against an 8 s target. | Routing and weather timings are now logged; check on the hosted app |
