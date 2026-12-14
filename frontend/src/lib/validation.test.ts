import { describe, expect, it } from 'vitest'
import {
  defaultDeparture,
  toLocalInput,
  toUtcIso,
  validateDeparture,
  validateLoad,
  validatePlaces,
} from './validation'

describe('validateLoad', () => {
  it.each(['0', '80000', '80,000', '35000'])('accepts %s', (v) => {
    expect(validateLoad(v)).toBeNull()
  })
  it.each(['-1', '80001', '1.5', '', 'abc', '1,2,3', '1,00', ',000'])('rejects %s', (v) => {
    expect(validateLoad(v)).not.toBeNull()
  })
})

describe('validateDeparture', () => {
  const now = new Date(2026, 11, 15, 10, 0, 0)
  const at = (offsetMs: number) => toLocalInput(new Date(now.getTime() + offsetMs))
  const MIN = 60_000

  it('accepts exactly now minus 15 min and now plus 7 days', () => {
    expect(validateDeparture(at(-15 * MIN), now)).toBeNull()
    expect(validateDeparture(at(7 * 24 * 60 * MIN), now)).toBeNull()
  })
  it('rejects one minute outside either edge', () => {
    expect(validateDeparture(at(-16 * MIN), now)).not.toBeNull()
    expect(validateDeparture(at(7 * 24 * 60 * MIN + MIN), now)).not.toBeNull()
  })
  it('rejects empty input', () => {
    expect(validateDeparture('', now)).not.toBeNull()
  })
  it('defaults to the next full hour', () => {
    expect(defaultDeparture(new Date(2026, 11, 15, 10, 30))).toBe('2026-12-15T11:00')
    expect(defaultDeparture(new Date(2026, 11, 15, 10, 0))).toBe('2026-12-15T11:00')
  })
})

describe('toUtcIso across the US DST change (TZ is America/Chicago in the test config)', () => {
  it('uses CST before 2026-03-08 and CDT after', () => {
    expect(toUtcIso('2026-03-07T12:00')).toBe('2026-03-07T18:00:00Z')
    expect(toUtcIso('2026-03-08T12:00')).toBe('2026-03-08T17:00:00Z')
  })
})

describe('toUtcIso', () => {
  it('converts the local input to UTC ISO with Z', () => {
    const local = new Date(2026, 11, 15, 8, 0)
    const iso = toUtcIso(toLocalInput(local))
    expect(iso).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:00Z$/)
    expect(new Date(iso).getTime()).toBe(local.getTime())
  })
})

describe('validatePlaces', () => {
  const chicago = { label: 'Chicago', lat: 41.8781, lon: -87.6298 }
  it('rejects the same place and places under 1 mi apart', () => {
    expect(validatePlaces(chicago, chicago)).not.toBeNull()
    expect(validatePlaces(chicago, { ...chicago, lat: chicago.lat + 0.01 })).not.toBeNull()
  })
  it('accepts places at least 1 mi apart', () => {
    expect(validatePlaces(chicago, { ...chicago, lat: chicago.lat + 0.02 })).toBeNull()
  })
})
