import { describe, expect, it } from 'vitest'
import { samplePlan } from '../api/fixtures'
import { displayZone, frameTimeIso, hourValueText, shadingLabel } from './forecast'
import { createHourStore, MAX_HOUR } from './hourStore'
import { truckData } from './mapData'

describe('labels', () => {
  const start = '2026-01-13T20:00:00Z'
  it('formats the shading label and aria-valuetext in the route zone', () => {
    expect(shadingLabel(start, 0, 'America/Chicago')).toBe('Shading: weather at Tue 14:00 CST')
    expect(hourValueText(start, 6, 'America/Chicago')).toBe(
      'Tue 20:00 CST, 6 hours after departure',
    )
    expect(hourValueText(start, 1, null)).toBe('Tue 21:00 UTC, 1 hour after departure')
  })

  it('moves from CST to CDT across the US DST change', () => {
    const s = '2026-03-08T06:00:00Z'
    expect(shadingLabel(s, 0, 'America/Chicago')).toContain('Sun 00:00 CST')
    expect(shadingLabel(s, 3, 'America/Chicago')).toContain('Sun 04:00 CDT')
    expect(frameTimeIso(s, 48)).toBe('2026-03-10T06:00:00.000Z')
  })

  it("uses route A's first checkpoint zone, else UTC", () => {
    expect(displayZone(samplePlan.routes)).toBe('America/Chicago')
    expect(displayZone([])).toBeNull()
    const a = samplePlan.routes[0]
    const noTzFirst = {
      ...a,
      checkpoints: a.checkpoints.map((c, i) => (i === 0 ? { ...c, tz: null } : c)),
    }
    expect(displayZone([noTzFirst])).toBe('America/Chicago')
    expect(
      displayZone([{ ...a, checkpoints: a.checkpoints.map((c) => ({ ...c, tz: null })) }]),
    ).toBeNull()
  })
})

describe('hour store', () => {
  it('clamps, notifies only on change, and unsubscribes', () => {
    const store = createHourStore()
    let calls = 0
    const off = store.subscribe(() => (calls += 1))
    store.set(5)
    store.set(5)
    store.set(99)
    expect([store.get(), calls]).toEqual([MAX_HOUR, 2])
    off()
    store.set(0)
    expect(calls).toBe(2)
  })
})

describe('truckData', () => {
  it('shows trucks in transit and one combined Arrived label per destination point', () => {
    const start = truckData(samplePlan.routes, 0)
    expect(start.moving).toHaveLength(3)
    expect(start.arrived).toHaveLength(0)
    const late = truckData(samplePlan.routes, 48)
    expect(late.arrived.length).toBeGreaterThan(0)
    expect(late.arrived.every((a) => a.text.startsWith('Arrived: '))).toBe(true)
    expect(
      late.moving.length + late.arrived.flatMap((a) => a.text.slice(9).split(', ')).length,
    ).toBe(3)
  })

  it('spreads trucks that share a position so every letter shows', () => {
    const { moving } = truckData(samplePlan.routes, 0) // all three start at the origin
    expect(new Set(moving.map((m) => m.offsetPx[0])).size).toBe(3)
    expect(moving.map((m) => m.offsetPx[0]).sort((x, y) => x - y)).toEqual([-22, 0, 22])
  })

  it('merges routes arriving at the same point into one label', () => {
    const routes = samplePlan.routes.map((r) => ({
      ...r,
      truck_track: r.truck_track.map(() => null),
    }))
    const { arrived, moving } = truckData(routes, 5)
    expect(moving).toHaveLength(0)
    expect(arrived).toHaveLength(1)
    expect(arrived[0].text).toBe('Arrived: A, B, C')
  })
})
