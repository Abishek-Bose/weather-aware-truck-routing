export type Level = 'Low' | 'Moderate' | 'High' | 'Severe' | 'No Travel' | 'Unknown'
export type RouteId = 'A' | 'B' | 'C'
export type Interval = 10 | 25 | 50

export interface Place {
  label: string
  lat: number
  lon: number
}
export interface PlanRequest {
  origin: Place
  destination: Place
  departure_utc: string // ISO-8601 with Z
  load_lb: number // whole pounds 0..80000
  interval_mi: Interval
  demo?: boolean
}
export interface Weather {
  gust_mph: number | null
  wind_mph: number | null
  rain_in_hr: number | null
  snow_in_hr: number | null
}
export interface Checkpoint {
  index: number
  mile: number
  lat: number
  lon: number
  eta_utc: string
  tz: string | null // IANA zone for display; null means show UTC
  weather: Weather | null // null means no forecast
  levels: { wind: Level; rain: Level; snow: Level; overall: Level }
  incomplete: boolean
  reason: string
}
export interface RouteSummary {
  low_mi: number
  moderate_mi: number
  high_mi: number
  severe_mi: number
  no_travel_mi: number
  unknown_mi: number
  avg_risk: number | null
  worst: Level
  coverage: number // 0..1
}
export interface Stretch {
  level: Level
  path: [number, number][] // [lon, lat]
}
export interface Route {
  id: RouteId
  distance_mi: number
  duration_s: number
  geometry: [number, number][] // [lon, lat], decoded by the server
  summary: RouteSummary
  stretches: Stretch[]
  truck_track: ([number, number] | null)[] // [lon, lat] per heatmap hour; null once arrived
  checkpoints: Checkpoint[]
}
export interface Recommendation {
  recommended_id: RouteId | null
  ranked_ids: RouteId[]
  reason: string
  no_safe_route: boolean
  insufficient_forecast: boolean
}
export interface PlanResponse {
  plan_id: string
  departure_utc: string
  load_lb: number
  interval_mi: Interval
  demo: boolean
  heatmap_start_utc: string // hour 0 of the heatmap and the truck tracks
  routes: Route[]
  recommendation: Recommendation
  notes: string[]
}
export type GeocodeResult = Place
export interface ApiError {
  error: string // already mapped to a user-facing message by the client
  fields?: Record<string, string[]>
}

export type Metric = 'risk' | 'wind' | 'rain' | 'snow'
export interface HeatmapResponse {
  plan_id: string
  start_utc: string
  hours: number
  spacing_mi: number
  partial: boolean // some cells have no forecast because a weather request failed
  cells: { lat: number[]; lon: number[] }
  // Risk levels 0..4 (Low..No Travel) from the server, or -1 for no forecast.
  // index = cell * hours + hour. The wind levels already include the load rules.
  levels: { overall: number[]; wind: number[]; rain: number[]; snow: number[] }
}
