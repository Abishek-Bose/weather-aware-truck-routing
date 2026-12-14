# Weather-Aware Truck Routing — Roadmap

**Budget:** 16 working hours over 4 days · **Plan date:** 14 Dec 2026
**Related:** [PRD.md](PRD.md) · [Architecture board (FigJam)](https://www.figma.com/board/NYLJ5dnjT9qdJO6pErYt1I/) · [Architecture diagram](docs/images/architecture.png)

The core logic is tested on day 1 and the API is live on day 2, so days 3 and 4 build on a working, hosted app. Day 3 gets the most hours because the map and heatmap carry 40% of the grade. Each day ends at a gate; if a gate slips, the [cut list](#cut-list) decides what is dropped.

![Delivery roadmap: 4 days, 16 hours, 4 gates](docs/images/delivery-roadmap.png)

## Architecture this plan builds

![System architecture: browser, Django layers, external APIs](docs/images/architecture.png)

The full board, including the request pipeline, risk rules and delivery flow, is on [FigJam](https://www.figma.com/board/NYLJ5dnjT9qdJO6pErYt1I/). Component details are in [PRD §6 Technical design](PRD.md#6-technical-design).

---

## Phases at a glance

| Day | Hours | Phase | Gate at the end | Exit criteria |
| --- | --- | --- | --- | --- |
| 1 | 4 | Logic first | **G1 · Logic proven** | Routing provider chosen; every risk boundary and ranking test green in CI |
| 2 | 4 | Backend pipeline | **G2 · API live** | `POST /api/plan` returns 3 scored routes from the hosted URL |
| 3 | 5 | UI and heatmap | **G3 · Feature complete** | Every Must requirement can be shown in the browser |
| 4 | 3 | Harden and ship | **G4 · Submitted** | Release checklist ticked; repo, app and Loom links sent |

## Critical path

Any delay on this chain delays the submission. Everything else can move.

```mermaid
flowchart LR
  A["R1.1 API spike"] --> B["R2.1 routing_client"]
  B --> C["R2.4 /api/plan"]
  C --> D["R2.5 Deploy skeleton"]
  D --> E["R3.2 Map + routes"]
  E --> F["R3.5 Heatmap + slider"]
  F --> G["R4.5 Release + Loom"]
  R["R1.3 risk.py<br/>R1.4 recommend.py"] --> C
  W["R2.3 weather_client"] --> C
  H["R3.4 /api/heatmap"] --> F
```

---

## Day 1 — Logic first (4 h)

Goal: the risk and ranking rules exist as pure, fully tested Python before any UI or API work.

| ID | Task | Est. | Done when | PRD ref |
| --- | --- | --- | --- | --- |
| R1.1 | **API spike.** Get TomTom and HERE keys; request a truck route with gross weight in kg and alternatives for a 1,000 mi trip; call Open-Meteo for 100 points in one request; check whether `precipitation_unit=inch` converts snowfall and how a many-location request counts against the free quota; save the raw responses as test fixtures | 1.0 h | Provider chosen; snowfall unit and quota cost per plan written down; fixtures saved under `backend/routing/tests/fixtures/` | FR-5, FR-8 |
| R1.2 | **Repo scaffold.** Monorepo with `/backend` (Django + DRF) and `/frontend` (Vite + React + TS); ruff, eslint, prettier; GitHub Actions running pytest, tsc and the build; `.env.example` | 0.5 h | CI green on an empty test | §6 |
| R1.3 | **`risk.py`.** Thresholds with half-open ranges, load rules, worst factor wins, Unknown and incomplete handling, reason strings | 1.0 h | Cases W-01 to W-10, R-01 to R-06, S-01 to S-06, C-01 to C-03 pass | FR-9, §4 |
| R1.4 | **`recommend.py`.** Miles per checkpoint (halfway rule), distance-weighted average risk, sort key with the No Travel and forecast coverage checks first, tie rounding, reason line, no-safe-route and not-enough-forecast results | 0.75 h | Cases K-01 to K-09 pass | FR-10, FR-11 |
| R1.5 | **`geo.py`.** Haversine, cumulative distance, checkpoints every N mi plus both ends, each with its segment and position for ETA interpolation; mile markers scaled to the routing API's distance. Decoding the provider's geometry moves to R2.1 | 0.75 h | Tests for an 8 mi trip, a 2,000 mi trip and each interval pass | FR-6 |

- [ ] **Gate G1 · Logic proven** — provider chosen, all of the above green in CI

## Day 2 — Backend pipeline (4 h)

Goal: a real request returns 3 scored, ranked routes from a hosted URL.

| ID | Task | Est. | Done when | PRD ref |
| --- | --- | --- | --- | --- |
| R2.1 | **`routing_client.py`.** Decode the provider's route geometry to lat/lon points; truck route with gross weight (load + 35,000 lb, max 80,000 lb, in kg) and alternatives; remove routes sharing over 90% of their distance; via-point detours when fewer than 3; geocoding; 10 s timeout and 1 retry | 1.0 h | Fixture tests return 3 distinct routes; cases G-01 and G-02 pass; error tests return clear exceptions | FR-1, FR-3, FR-5 |
| R2.2 | **`eta.py`.** ETA from cumulative segment drive time, interpolated within segments; UTC; time zone per checkpoint for display | 0.5 h | Tests cover a segment midpoint, a time-zone crossing and a DST change | FR-7 |
| R2.3 | **`weather_client.py`.** Batched Open-Meteo call (chunked if the URL gets long); first hourly row at or after the ETA for gust, rain and snow, nearest hour for sustained wind; rain = rain + showers; units mph and inches; cache by 0.1° grid and hour; Unknown past the horizon or on a 429 or 5xx | 1.0 h | Cases T-01 to T-04 and U-01 pass; a second identical call makes no HTTP request | FR-8 |
| R2.4 | **`plan_pipeline.py` + `POST /api/plan`.** Serializer validation, pipeline, `PlanSnapshot` model, throttles on `/plan` and `/geocode`, CORS, Django database cache, `GET /api/health`, one structured log line per plan with the weather call count | 1.0 h | Integration test with mocked providers passes; invalid input returns 400 with field errors | FR-2 to FR-4, §6, §7 |
| R2.5 | **Deploy a skeleton.** Backend on an always-on host with env vars (no Redis); frontend placeholder on Vercel calling `/api/health`; uptime ping every 10 min | 0.5 h | Both URLs load in a fresh incognito window | §7 |

- [ ] **Gate G2 · API live** — `POST /api/plan` works on the hosted URL

## Day 3 — UI and heatmap (5 h)

Goal: every Must requirement can be shown in the browser, and the slider stays smooth.

| ID | Task | Est. | Done when | PRD ref |
| --- | --- | --- | --- | --- |
| R3.1 | **App shell + trip panel.** MUI theme (risk colours, spacing, type scale); layout from the wireframe; origin and destination MUI Autocomplete (debounced 300 ms); departure picker; load weight; interval; inline validation | 1.0 h | Invalid input blocks the request; a valid form calls `/api/plan` | FR-1 to FR-4 |
| R3.2 | **Map.** MapLibre basemap; deck.gl path layers coloured per stretch on every route, with outlines and A/B/C labels; recommended route on top; every checkpoint drawn, Low dots smaller at low zoom; legend "Route colours: weather when the truck gets there"; popup with ETA and weather; card ↔ route highlight; fit to bounds | 1.5 h | Popups show every field in FR-13; hover highlights in both directions; overlapping routes can be told apart | FR-12, FR-13 |
| R3.3 | **Route cards + banner + states.** Summary per route, stacked level bar, Recommended badge and reason, loading skeletons, error with Retry, no-safe-route banner, not-enough-forecast banner, fewer-than-3 note (MUI Card, Chip and Alert) | 0.5 h | Each state in PRD §5 is shown with fixture data | FR-10, FR-11, FR-16 |
| R3.4 | **`heatmap.py` + `GET /api/heatmap`.** Cells about 20 mi apart within 30 mi of any route, at most 500 cells, 49 hourly frames, flat integer arrays, cached per plan | 0.75 h | Payload under 500 KB gzipped for a 1,000 mi trip; cell cap holds on a 2,500 mi trip | FR-14 |
| R3.5 | **Heatmap layer + forecast bar.** Grid of cells (not deck.gl's `HeatmapLayer`) at 40–50% opacity, one precomputed colour array per hour; MUI Slider whose change handler updates only the heatmap layer's hour, play and pause, keyboard steps; label "Shading: weather at …"; metric toggle; legend; truck marker per route | 1.25 h | 60 fps while dragging with 4× CPU slowdown in a Chrome Performance recording; zero `/api/` requests while dragging | FR-14, FR-15 |

- [ ] **Gate G3 · Feature complete** — every Must requirement can be shown

## Day 4 — Harden and ship (3 h)

Goal: nothing broken for the reviewer, everything explained.

| ID | Task | Est. | Done when | PRD ref |
| --- | --- | --- | --- | --- |
| R4.1 | **Edge cases + storm demo.** A fixed storm trip from recorded routing and weather responses (weather covering all three intervals and the heatmap grid), timestamps shifted so hour 0 is the departure, behind a "Try the winter storm demo" link with a "Demo data" badge; work through the edge-case list in PRD §8 | 0.75 h | Demo shows Severe and No Travel stretches at every interval; every edge case ticked | FR-16, §8 |
| R4.2 | **UI tests.** Run the 6 end-to-end scenarios in Chrome, in a new tab at 1366×768 and 1440 px, reading the network log for zero `/api/` requests during the slider test, with screenshots saved to `docs/qa/`; Vitest: form, cards, banner, slider keys | 0.75 h | Vitest passes in CI; all 6 scenarios pass in Chrome with screenshots | §8 |
| R4.3 | **Performance pass.** Slider profile with 4× CPU slowdown, Lighthouse on the hosted URL, payload sizes, weather calls per plan; record the numbers in the README | 0.25 h | Targets in PRD §7 met or the gap written down | §7 |
| R4.4 | **README.** Setup, architecture image and FigJam link, assumptions from PRD §4, trade-offs, test commands, links to PRD and roadmap | 0.5 h | A new developer can run it locally from the README alone | §9 |
| R4.5 | **Release + Loom + submit.** Final deploy, release checklist, 5–10 minute Loom, send repo, app and Loom links | 0.75 h | Submission sent | §9 |

- [ ] **Gate G4 · Submitted** — release checklist ticked, links sent

### Loom outline (8–9 min)

| Time | Content |
| --- | --- |
| 0:00–1:00 | Problem, approach, architecture diagram |
| 1:00–4:00 | Demo: happy path, checkpoint popup, storm demo, load weight flipping a stretch to No Travel, slider and truck markers |
| 4:00–7:00 | Code: `risk.py` and its boundary tests, `recommend.py` sort key, ETA interpolation, heatmap payload format |
| 7:00–8:30 | Assumptions where the spec is silent, trade-offs, what comes next |

---

## Cut list

If a gate slips, drop items from the top until the plan fits.

1. Bottom-sheet layout below 1024 px
2. Metric toggle (keep the risk heatmap only)
3. Postgres when hosted (stay on SQLite)

Never cut: risk and ranking tests, 3 routes, ETA-based weather, the heatmap slider, the truck marker, the storm demo, the README assumptions.

## Risks and mitigations

| Risk | Signal to watch | Mitigation |
| --- | --- | --- |
| Routing API returns fewer than 3 routes | Spike in R1.1 returns 1–2 alternatives | Via-point detours in R2.1 |
| Free-tier limits or slow key sign-up | Sign-up needs approval or a card | Test both providers in the first hour; cache aggressively; tests run on fixtures |
| Calm weather on review day | Live forecast shows only Low | Storm demo from a recorded response (R4.1) |
| Server asleep when the reviewer opens it | First request takes over 10 s | Always-on host plus health ping (R2.5) |
| Heatmap stutters | Frames over 16 ms in the profile | Smaller grid, integer arrays, swap a precomputed colour array per hour |
| Weather quota runs out | Weather calls per plan in the logs; Unknown checkpoints on the hosted app | 500-cell cap, 30 min cache, cost measured in R1.1 |
| Weather read from the wrong hour | Cases T-01 to T-03 fail | First row at or after the ETA (R2.3) |
| Scope creep past 16 h | Day runs over its hours in the time log | Apply the cut list at the gate, not at the end |

## Time log

Fill this in at the end of each day; it shows the timebox was respected.

| Day | Planned | Actual | Gate met? | Notes |
| --- | --- | --- | --- | --- |
| 1 | 4.0 h | | | |
| 2 | 4.0 h | | | |
| 3 | 5.0 h | | | |
| 4 | 3.0 h | | | |
| **Total** | **16.0 h** | | | |

## After v1 (not in the 16 hours)

- Hours-of-service breaks in ETAs (30 min after 8 h, 10 h rest after 11 h of driving)
- Suggest a safer departure time when every route has No Travel miles
- Shareable plan links from `PlanSnapshot`
- Multi-stop trips
- Bottom-sheet mobile layout, if it was cut
