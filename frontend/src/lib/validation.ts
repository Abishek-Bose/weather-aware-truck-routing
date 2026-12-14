import type { Place } from '../api/types'

export const MAX_LOAD_LB = 80000
export const MIN_DISTANCE_MI = 1
const FIFTEEN_MIN_MS = 15 * 60 * 1000
const SEVEN_DAYS_MS = 7 * 24 * 60 * 60 * 1000

// Plain digits, or digits with commas only as thousands separators.
const LOAD_PATTERN = /^(\d+|\d{1,3}(,\d{3})+)$/

/** Whole pounds from 0 to 80,000. Returns an error message, or null when valid. */
export function validateLoad(text: string): string | null {
  const clean = text.trim()
  if (!LOAD_PATTERN.test(clean)) return 'Enter whole pounds, for example 35000'
  if (parseLoad(clean) > MAX_LOAD_LB) return 'Load must be 80,000 lb or less'
  return null
}

export const parseLoad = (text: string): number => Number(text.trim().replace(/,/g, ''))

const pad = (n: number) => String(n).padStart(2, '0')

/** Value for a datetime-local input, in the browser's local time. */
export function toLocalInput(date: Date): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function departureRange(now: Date): { min: Date; max: Date } {
  return {
    min: new Date(now.getTime() - FIFTEEN_MIN_MS),
    max: new Date(now.getTime() + SEVEN_DAYS_MS),
  }
}

/** The next full hour after `now`. */
export function defaultDeparture(now: Date): string {
  const next = new Date(now)
  next.setHours(next.getHours() + 1, 0, 0, 0)
  return toLocalInput(next)
}

export function validateDeparture(local: string, now: Date): string | null {
  const date = new Date(local)
  if (!local || Number.isNaN(date.getTime())) return 'Choose a departure time'
  const { min, max } = departureRange(now)
  // The input has minute precision, so compare against the range truncated to the minute.
  const t = date.getTime()
  if (t < Math.ceil(min.getTime() / 60000) * 60000) return 'Departure cannot be in the past'
  if (t > max.getTime()) return 'Departure must be within 7 days'
  return null
}

/** Local datetime-local value to UTC ISO-8601 with Z. */
export const toUtcIso = (local: string): string =>
  new Date(local).toISOString().replace('.000Z', 'Z')

export function distanceMiles(a: Place, b: Place): number {
  const rad = (d: number) => (d * Math.PI) / 180
  const h =
    Math.sin(rad(b.lat - a.lat) / 2) ** 2 +
    Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(rad(b.lon - a.lon) / 2) ** 2
  return 2 * 3958.8 * Math.asin(Math.sqrt(h))
}

export function validatePlaces(origin: Place | null, destination: Place | null): string | null {
  if (!origin || !destination) return null
  return distanceMiles(origin, destination) < MIN_DISTANCE_MI
    ? 'Origin and destination must be at least 1 mi apart'
    : null
}
