import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { samplePlan } from '../api/fixtures'
import type { Checkpoint } from '../api/types'
import CheckpointPopup from './CheckpointPopup'

const base: Checkpoint = {
  index: 1,
  mile: 250,
  lat: 40,
  lon: -90,
  eta_utc: '2026-01-13T20:00:00Z',
  tz: 'America/Chicago',
  weather: { gust_mph: 47, wind_mph: 30, rain_in_hr: 0.1, snow_in_hr: 0.25 },
  levels: { wind: 'No Travel', rain: 'Low', snow: 'Low', overall: 'No Travel' },
  incomplete: false,
  reason: 'Gust 47 mph with 35,000 lb load: No Travel',
}

describe('CheckpointPopup', () => {
  it('shows a gust of 34.9 mph as 34.9, not 35', () => {
    const w = { ...base.weather!, gust_mph: 34.9 }
    render(<CheckpointPopup checkpoint={{ ...base, weather: w }} x={0} y={0} />)
    expect(screen.getByText(/Gust 34\.9 mph/)).toBeInTheDocument()
  })

  it('flips left and up near the map edges using its measured size', () => {
    const width = vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(240)
    const height = vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(120)
    const cw = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(900)
    const ch = vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(600)
    const { unmount } = render(<CheckpointPopup checkpoint={base} x={100} y={100} />)
    expect(screen.getByRole('dialog')).toHaveStyle({ left: '112px', top: '112px' })
    unmount()
    render(<CheckpointPopup checkpoint={base} x={860} y={560} />)
    expect(screen.getByRole('dialog')).toHaveStyle({ left: '608px', top: '428px' })
    width.mockRestore()
    height.mockRestore()
    cw.mockRestore()
    ch.mockRestore()
  })

  it('shows mile, local time, weather, level and reason', () => {
    render(<CheckpointPopup checkpoint={base} x={0} y={0} />)
    expect(screen.getByText('250.0 mi · Tue 14:00 CST')).toBeInTheDocument()
    expect(screen.getByText('No Travel')).toBeInTheDocument()
    expect(screen.getByText('Gust 47.0 mph · Wind 30.0 mph')).toBeInTheDocument()
    expect(screen.getByText('Rain 0.10 in/hr · Snow 0.25 in/hr')).toBeInTheDocument()
    expect(screen.getByText(/Gust 47 mph with 35,000 lb load/)).toBeInTheDocument()
  })

  it('shows a dash for a missing value in partial weather', () => {
    const partial = { ...base, weather: { ...base.weather!, gust_mph: null, snow_in_hr: null } }
    render(<CheckpointPopup checkpoint={partial} x={0} y={0} />)
    expect(screen.getByText('Gust — · Wind 30.0 mph')).toBeInTheDocument()
    expect(screen.getByText('Rain 0.10 in/hr · Snow —')).toBeInTheDocument()
  })

  it('shows No forecast and UTC when weather and zone are null', () => {
    const unknown = samplePlan.routes[0].checkpoints.find((c) => c.weather === null)!
    render(<CheckpointPopup checkpoint={{ ...unknown, tz: null }} x={0} y={0} />)
    expect(screen.getByText('No forecast')).toBeInTheDocument()
    expect(screen.getByText('Unknown')).toBeInTheDocument()
    expect(screen.getByText(/UTC/)).toBeInTheDocument()
  })
})
