import Box from '@mui/material/Box'
import Button from '@mui/material/Button'
import Slider from '@mui/material/Slider'
import ToggleButton from '@mui/material/ToggleButton'
import ToggleButtonGroup from '@mui/material/ToggleButtonGroup'
import Typography from '@mui/material/Typography'
import { useEffect, useState } from 'react'
import type { Metric, Route } from '../api/types'
import { displayZone, hourValueText, shadingLabel } from '../lib/forecast'
import { METRICS } from '../lib/heatmap'
import { MAX_HOUR, useHour, type HourStore } from '../lib/hourStore'

export const PLAY_STEP_MS = 500
const MARKS = Array.from({ length: MAX_HOUR / 6 + 1 }, (_, i) => ({
  value: i * 6,
  label: `${i * 6} h`,
}))

interface Props {
  routes: Route[]
  startUtc: string | null
  store: HourStore
  metric: Metric
  onMetricChange: (metric: Metric) => void
  partial?: boolean // some shading cells have no forecast
  heatmapStatus: 'idle' | 'loading' | 'ready' | 'error'
  onRetryHeatmap: () => void
}

export default function ForecastBar({
  routes,
  startUtc,
  store,
  metric,
  onMetricChange,
  partial = false,
  heatmapStatus,
  onRetryHeatmap,
}: Props) {
  const hour = useHour(store)
  const [playing, setPlaying] = useState(false)
  const tz = displayZone(routes)
  const enabled = startUtc !== null && routes.length > 0

  // One hour every 500 ms, stopping at 48. Only the store changes; no request is made.
  useEffect(() => {
    if (!playing) return
    const timer = setInterval(() => {
      if (store.get() >= MAX_HOUR) setPlaying(false)
      else store.set(store.get() + 1)
    }, PLAY_STEP_MS)
    return () => clearInterval(timer)
  }, [playing, store])

  const togglePlay = () => {
    if (!playing && store.get() >= MAX_HOUR) store.set(0)
    setPlaying((p) => !p)
  }

  // Space plays and pauses when the slider has focus (buttons already use Space themselves).
  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.key === ' ' && (event.target as HTMLElement).matches('input[type="range"]')) {
      event.preventDefault()
      togglePlay()
    }
  }

  return (
    <Box
      component="section"
      aria-label="Forecast"
      onKeyDown={onKeyDown}
      sx={{
        height: '100%',
        display: 'flex',
        alignItems: 'center',
        gap: 2,
        px: 2,
        background: '#fff',
        borderTop: '1px solid #CBD5E1',
      }}
    >
      {!enabled ? (
        <Typography variant="body2" color="text.secondary">
          Forecast slider: available after you find routes
        </Typography>
      ) : (
        <>
          <Button
            variant="outlined"
            size="small"
            onClick={togglePlay}
            aria-label={playing ? 'Pause' : 'Play'}
            sx={{ minWidth: 72 }}
          >
            {playing ? 'Pause' : 'Play'}
          </Button>
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography variant="body2" sx={{ fontWeight: 700 }}>
              {shadingLabel(startUtc, hour, tz)}
            </Typography>
            {partial && (
              <Typography variant="caption" role="status" color="text.secondary">
                Some shading is missing: the forecast service did not respond for part of the
                corridor.
              </Typography>
            )}
            <Slider
              size="small"
              min={0}
              max={MAX_HOUR}
              step={1}
              shiftStep={6}
              marks={MARKS}
              value={hour}
              onChange={(_, value) => store.set(value as number)}
              getAriaLabel={() => 'Forecast hour'}
              getAriaValueText={(value) => hourValueText(startUtc, value, tz)}
              sx={{ mt: 0.5, mb: 1.5 }}
            />
          </Box>
          <Box sx={{ display: 'grid', gap: 0.5, justifyItems: 'start' }}>
            <ToggleButtonGroup
              exclusive
              size="small"
              value={metric}
              aria-label="Shading metric"
              onChange={(_, next: Metric | null) => next && onMetricChange(next)}
            >
              {METRICS.map((m) => (
                <ToggleButton key={m.metric} value={m.metric} sx={{ px: 1.25, py: 0.25 }}>
                  {m.label}
                </ToggleButton>
              ))}
            </ToggleButtonGroup>
            {heatmapStatus === 'loading' && (
              <Typography variant="caption" role="status">
                Loading weather shading
              </Typography>
            )}
            {heatmapStatus === 'error' && (
              <Typography variant="caption" role="alert">
                Weather shading unavailable{' '}
                <Button size="small" onClick={onRetryHeatmap} sx={{ py: 0, minWidth: 0 }}>
                  Retry
                </Button>
              </Typography>
            )}
          </Box>
        </>
      )}
    </Box>
  )
}
