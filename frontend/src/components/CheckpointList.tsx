import Box from '@mui/material/Box'
import Button from '@mui/material/Button'
import Typography from '@mui/material/Typography'
import { useId, useState } from 'react'
import type { Route } from '../api/types'
import { formatLocalTime, formatMiles } from '../lib/format'
import { levelMeta } from '../lib/levels'
import LevelMarker from './LevelMarker'

interface Props {
  route: Route
}

/** Keyboard and screen-reader route to the checkpoint details the map popup shows. */
export default function CheckpointList({ route }: Props) {
  const [open, setOpen] = useState(false)
  const listId = useId()
  return (
    <Box>
      <Button
        size="small"
        aria-expanded={open}
        aria-controls={listId}
        onClick={() => setOpen((o) => !o)}
      >
        {open ? 'Hide' : 'Show'} checkpoints for Route {route.id}
      </Button>
      {open && (
        <Box
          id={listId}
          component="ul"
          aria-label={`Checkpoints for Route ${route.id}`}
          sx={{
            m: 0,
            p: 0,
            listStyle: 'none',
            display: 'grid',
            gap: 0.5,
            maxHeight: 220,
            overflowY: 'auto',
          }}
        >
          {route.checkpoints.map((c) => (
            <Typography component="li" variant="caption" key={c.index} sx={{ display: 'block' }}>
              <strong>{formatMiles(c.mile)}</strong> · {formatLocalTime(c.eta_utc, c.tz)} ·{' '}
              <Box component="span" sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5 }}>
                <LevelMarker level={c.levels.overall} size={11} />
                {levelMeta(c.levels.overall).label}
              </Box>{' '}
              · {c.reason}
            </Typography>
          ))}
        </Box>
      )}
    </Box>
  )
}
