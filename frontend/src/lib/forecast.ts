import type { Route } from '../api/types'
import { formatLocalTime } from './format'

/** Time of a heatmap frame: start (UTC, floored to the hour) plus whole hours. */
export const frameTimeIso = (startUtc: string, hour: number): string =>
  new Date(new Date(startUtc).getTime() + hour * 3_600_000).toISOString()

/** Zone for display: the first non-null checkpoint zone, route A first, else UTC. */
export function displayZone(routes: Route[]): string | null {
  const ordered = [...routes].sort((a, b) => Number(b.id === 'A') - Number(a.id === 'A'))
  for (const route of ordered) {
    const tz = route.checkpoints.find((c) => c.tz)?.tz
    if (tz) return tz
  }
  return null
}

export const frameLabel = (startUtc: string, hour: number, tz: string | null): string =>
  formatLocalTime(frameTimeIso(startUtc, hour), tz)

export const shadingLabel = (startUtc: string, hour: number, tz: string | null): string =>
  `Shading: weather at ${frameLabel(startUtc, hour, tz)}`

export const hourValueText = (startUtc: string, hour: number, tz: string | null): string =>
  `${frameLabel(startUtc, hour, tz)}, ${hour} ${hour === 1 ? 'hour' : 'hours'} after departure`
