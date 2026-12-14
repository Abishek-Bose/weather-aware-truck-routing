import type { ApiError, GeocodeResult, HeatmapResponse, PlanRequest, PlanResponse } from './types'

export class ApiRequestError extends Error {
  readonly status: number
  readonly body: ApiError

  constructor(status: number, body: ApiError) {
    super(body.error)
    this.name = 'ApiRequestError'
    this.status = status
    this.body = body
  }
}

export const PLAN_TIMEOUT_MS = 45_000
const GEOCODE_TIMEOUT_MS = 10_000

const UNEXPECTED = 'Unexpected response from the server'
const NETWORK = "Can't reach the server. Check your connection and retry"
const THROTTLED = 'Too many requests, wait a minute and retry'
const GENERIC = 'Something went wrong. Retry'

const baseUrl = () => (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')

const isObject = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null

/** Turns an error body into one clear message, or the generic one. */
function errorBody(status: number, body: unknown): ApiError {
  const fields =
    isObject(body) && isObject(body.fields) ? (body.fields as Record<string, string[]>) : undefined
  if (status === 429) return { error: THROTTLED, fields }
  if (isObject(body)) {
    if (typeof body.detail === 'string') return { error: body.detail, fields }
    if (typeof body.error === 'string') return { error: body.error, fields }
  }
  return { error: status >= 500 ? GENERIC : `Request failed (${status})`, fields }
}

async function request(path: string, init: RequestInit, timeoutMs: number): Promise<unknown> {
  const timeout = AbortSignal.timeout(timeoutMs)
  const signal = init.signal ? AbortSignal.any([init.signal, timeout]) : timeout
  let response: Response
  try {
    response = await fetch(`${baseUrl()}${path}`, { ...init, signal })
  } catch (err) {
    if (init.signal?.aborted) throw err // the caller cancelled; not an error to show
    if (timeout.aborted) throw new ApiRequestError(0, { error: 'The request timed out. Retry' })
    throw new ApiRequestError(0, { error: NETWORK })
  }
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) throw new ApiRequestError(response.status, errorBody(response.status, body))
  if (body === null) throw new ApiRequestError(response.status, { error: UNEXPECTED })
  return body
}

const isPlan = (b: unknown): b is PlanResponse =>
  isObject(b) &&
  typeof b.plan_id === 'string' &&
  typeof b.heatmap_start_utc === 'string' &&
  Array.isArray(b.notes) &&
  isObject(b.recommendation) &&
  Array.isArray(b.recommendation.ranked_ids) &&
  Array.isArray(b.routes) &&
  b.routes.every(
    (r) =>
      isObject(r) &&
      isObject(r.summary) &&
      Array.isArray(r.checkpoints) &&
      Array.isArray(r.geometry) &&
      Array.isArray(r.stretches) &&
      Array.isArray(r.truck_track),
  )

const isPlace = (p: unknown): p is GeocodeResult =>
  isObject(p) &&
  typeof p.label === 'string' &&
  typeof p.lat === 'number' &&
  typeof p.lon === 'number'

export async function postPlan(req: PlanRequest, signal?: AbortSignal): Promise<PlanResponse> {
  const body = await request(
    '/plan',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(req),
      signal,
    },
    PLAN_TIMEOUT_MS,
  )
  if (!isPlan(body)) throw new ApiRequestError(200, { error: UNEXPECTED })
  return body
}

/** The backend returns a plain array of `{label, lat, lon}`. */
export async function geocode(q: string, signal?: AbortSignal): Promise<GeocodeResult[]> {
  const body = await request(`/geocode?q=${encodeURIComponent(q)}`, { signal }, GEOCODE_TIMEOUT_MS)
  if (!Array.isArray(body) || !body.every(isPlace)) {
    throw new ApiRequestError(200, { error: UNEXPECTED })
  }
  return body
}

const isNumbers = (v: unknown): v is number[] =>
  Array.isArray(v) && v.every((n) => typeof n === 'number')

function isHeatmap(b: unknown): b is HeatmapResponse {
  if (!isObject(b) || !isObject(b.cells) || !isObject(b.levels)) return false
  const { lat, lon } = b.cells
  if (!isNumbers(lat) || !isNumbers(lon) || lat.length !== lon.length) return false
  if (typeof b.hours !== 'number' || typeof b.spacing_mi !== 'number') return false
  if (typeof b.partial !== 'boolean') return false
  const expected = lat.length * b.hours
  return (['overall', 'wind', 'rain', 'snow'] as const).every((k) => {
    const v = (b.levels as Record<string, unknown>)[k]
    return isNumbers(v) && v.length === expected
  })
}

export async function getHeatmap(planId: string, signal?: AbortSignal): Promise<HeatmapResponse> {
  const body = await request(
    `/heatmap?plan_id=${encodeURIComponent(planId)}`,
    { signal },
    PLAN_TIMEOUT_MS,
  )
  if (!isHeatmap(body)) throw new ApiRequestError(200, { error: UNEXPECTED })
  return body
}
