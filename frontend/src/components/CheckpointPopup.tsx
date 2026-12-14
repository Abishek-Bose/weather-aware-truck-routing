import Paper from '@mui/material/Paper'
import Typography from '@mui/material/Typography'
import type { Checkpoint } from '../api/types'
import { formatLocalTime, formatMiles } from '../lib/format'
import { levelMeta } from '../lib/levels'
import { POPUP_GAP, popupPosition } from '../lib/popup'
import LevelMarker from './LevelMarker'

interface Props {
  checkpoint: Checkpoint
  x: number
  y: number
}

const num = (v: number | null, unit: string, digits = 0) =>
  v === null ? '—' : `${v.toFixed(digits)} ${unit}`

export default function CheckpointPopup({ checkpoint, x, y }: Props) {
  const { weather, levels, mile, eta_utc, tz, reason } = checkpoint
  return (
    <Paper
      ref={(el: HTMLDivElement | null) => {
        // Measure the real size, then flip left or up so it never leaves the map.
        const map = el?.parentElement
        if (!el || !map) return
        const { left, top } = popupPosition(
          x,
          y,
          { width: el.offsetWidth, height: el.offsetHeight },
          { width: map.clientWidth, height: map.clientHeight },
        )
        el.style.left = `${left}px`
        el.style.top = `${top}px`
      }}
      elevation={4}
      role="dialog"
      aria-label={`Checkpoint at ${formatMiles(mile)}`}
      sx={{
        position: 'absolute',
        left: x + POPUP_GAP,
        top: y + POPUP_GAP,
        p: 1.25,
        width: 240,
        zIndex: 2,
        pointerEvents: 'none',
      }}
    >
      <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
        {formatMiles(mile)} · {formatLocalTime(eta_utc, tz)}
      </Typography>
      <Typography variant="body2" sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
        <LevelMarker level={levels.overall} size={12} />
        {levelMeta(levels.overall).label}
      </Typography>
      {weather ? (
        <>
          <Typography variant="body2">
            Gust {num(weather.gust_mph, 'mph', 1)} · Wind {num(weather.wind_mph, 'mph', 1)}
          </Typography>
          <Typography variant="body2">
            Rain {num(weather.rain_in_hr, 'in/hr', 2)} · Snow {num(weather.snow_in_hr, 'in/hr', 2)}
          </Typography>
        </>
      ) : (
        <Typography variant="body2">No forecast</Typography>
      )}
      <Typography variant="body2" color="text.secondary">
        {reason}
      </Typography>
    </Paper>
  )
}
