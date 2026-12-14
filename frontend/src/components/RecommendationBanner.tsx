import Box from '@mui/material/Box'
import Button from '@mui/material/Button'
import Typography from '@mui/material/Typography'
import type { Recommendation } from '../api/types'
import { ACCENT, LEVEL_COLORS } from '../theme'

interface Props {
  recommendation: Recommendation
  onRetry: () => void
  notes?: string[]
  bestCoverage?: number // share 0..1 of the best-covered route that has a forecast
}

export default function RecommendationBanner({
  recommendation,
  onRetry,
  notes = [],
  bestCoverage,
}: Props) {
  const { no_safe_route, insufficient_forecast, recommended_id, reason } = recommendation

  let title: string
  let border: string
  let background: string
  if (no_safe_route) {
    title = 'Do not depart at this time'
    border = LEVEL_COLORS.Severe
    background = '#FEF2F2'
  } else if (insufficient_forecast || !recommended_id) {
    title = 'Not enough forecast to recommend a route'
    border = '#64748B'
    background = '#F1F5F9'
  } else {
    title = `Recommended: Route ${recommended_id}`
    border = ACCENT
    background = '#EFF6FF'
  }

  return (
    <Box
      data-testid="recommendation-banner"
      sx={{ border: `2px solid ${border}`, background, borderRadius: 1, p: 1.25 }}
    >
      <Typography component="h2" variant="subtitle1" sx={{ fontWeight: 700 }}>
        {title}
      </Typography>
      {reason && reason !== title && <Typography variant="body2">{reason}</Typography>}
      {insufficient_forecast && (
        <Typography variant="body2">
          {bestCoverage === undefined
            ? 'The forecast does not cover enough of any route. '
            : `Only ${Math.round(bestCoverage * 100)}% of the best route has a forecast. `}
          Try again in a minute.
        </Typography>
      )}
      {notes.map((note) => (
        <Typography key={note} variant="body2" color="text.secondary">
          {note}
        </Typography>
      ))}
      {insufficient_forecast && (
        <Button size="small" variant="outlined" sx={{ mt: 1 }} onClick={onRetry}>
          Retry
        </Button>
      )}
    </Box>
  )
}
