import { describe, expect, it } from 'vitest'
import { formatDuration, formatLocalTime, formatMiles } from './format'

describe('formatMiles', () => {
  it('uses thousands separators and one decimal', () => {
    expect(formatMiles(1004.2)).toBe('1,004.2 mi')
    expect(formatMiles(0)).toBe('0.0 mi')
  })
})

describe('formatDuration', () => {
  it.each([
    [59 * 60, '59 min'],
    [60 * 60, '1 h 0 min'],
    [15 * 3600 + 22 * 60, '15 h 22 min'],
  ])('formats %i s as %s', (seconds, text) => {
    expect(formatDuration(seconds)).toBe(text)
  })
})

describe('formatLocalTime', () => {
  it('shows CST in winter', () => {
    expect(formatLocalTime('2026-01-13T20:00:00Z', 'America/Chicago')).toBe('Tue 14:00 CST')
  })
  it('switches to CDT after the US DST change', () => {
    expect(formatLocalTime('2026-03-07T20:00:00Z', 'America/Chicago')).toBe('Sat 14:00 CST')
    expect(formatLocalTime('2026-03-08T20:00:00Z', 'America/Chicago')).toBe('Sun 15:00 CDT')
  })
  it('falls back to UTC for a null or invalid zone', () => {
    expect(formatLocalTime('2026-01-13T20:00:00Z', null)).toBe('Tue 20:00 UTC')
    expect(formatLocalTime('2026-01-13T20:00:00Z', 'Not/AZone')).toBe('Tue 20:00 UTC')
  })
})
