import Box from '@mui/material/Box'
import Typography from '@mui/material/Typography'
import type { Metric } from '../api/types'
import { METRIC_TITLE, shadingLevels } from '../lib/heatmap'

/** Compact key for the heatmap shading. The route-colour key lives under the route cards. */
export default function MapLegend({ metric }: { metric: Metric | null }) {
  if (!metric) return null
  return (
    <Box
      component="section"
      aria-label="Shading key"
      sx={{
        position: 'absolute',
        left: 12,
        bottom: 12,
        zIndex: 1,
        maxWidth: 'calc(100% - 24px)',
        background: '#fff',
        borderRadius: 1,
        px: 1,
        py: 0.5,
        boxShadow: 2,
      }}
    >
      <Typography variant="caption" component="p" sx={{ fontWeight: 700 }}>
        Shading: {METRIC_TITLE[metric]} (no shading = no forecast)
      </Typography>
      <Box
        component="ul"
        aria-label="Shading levels"
        sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, m: 0, p: 0, listStyle: 'none' }}
      >
        {shadingLevels().map((l) => (
          <Typography
            component="li"
            variant="caption"
            key={l.label}
            sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}
          >
            <Box
              aria-hidden="true"
              sx={{
                width: 12,
                height: 12,
                // The same opacity over white as the map shading.
                background: `rgba(${l.rgb.join(',')}, ${l.alpha})`,
                border: '1px solid #475569',
              }}
            />
            {l.label}
          </Typography>
        ))}
      </Box>
    </Box>
  )
}
