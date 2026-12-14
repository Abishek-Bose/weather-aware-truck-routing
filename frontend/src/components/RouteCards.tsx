import Box from '@mui/material/Box'
import ButtonBase from '@mui/material/ButtonBase'
import Chip from '@mui/material/Chip'
import Typography from '@mui/material/Typography'
import type { PlanResponse, Route, RouteId } from '../api/types'
import { formatDuration, formatMiles } from '../lib/format'
import { LEVELS } from '../lib/levels'
import LevelMarker from './LevelMarker'
import { ACCENT, visuallyHidden } from '../theme'

interface Props {
  plan: PlanResponse
  selectedId: RouteId | null
  hoveredId: RouteId | null
  onHover: (id: RouteId | null) => void
  onSelect: (id: RouteId) => void
}

const UNKNOWN_NOTE_MIN_MI = 0.05

function MilesBar({ route }: { route: Route }) {
  const total = LEVELS.reduce((sum, l) => sum + (route.summary[l.milesKey] as number), 0)
  const label = LEVELS.map(
    (l) => `${l.label} ${formatMiles(route.summary[l.milesKey] as number)}`,
  ).join(', ')
  return (
    <Box
      sx={{
        position: 'relative',
        display: 'flex',
        height: 10,
        borderRadius: 1,
        overflow: 'hidden',
        background: '#E2E8F0',
      }}
    >
      <Box component="span" sx={visuallyHidden}>
        Miles by level: {label}
      </Box>
      {LEVELS.map((l) => {
        const miles = route.summary[l.milesKey] as number
        if (miles <= 0 || total <= 0) return null
        return (
          <Box
            key={l.level}
            aria-hidden="true"
            sx={{
              width: `${(miles / total) * 100}%`,
              borderRight: '1px solid #fff',
              background:
                l.level === 'Unknown'
                  ? `repeating-linear-gradient(45deg, ${l.color}, ${l.color} 3px, #fff 3px, #fff 5px)`
                  : l.color,
            }}
          />
        )
      })}
    </Box>
  )
}

function Card({
  route,
  recommended,
  selected,
  highlighted,
  onHover,
  onSelect,
}: {
  route: Route
  recommended: boolean
  selected: boolean
  highlighted: boolean
  onHover: Props['onHover']
  onSelect: Props['onSelect']
}) {
  const s = route.summary
  return (
    <ButtonBase
      onClick={() => onSelect(route.id)}
      onMouseEnter={() => onHover(route.id)}
      onMouseLeave={() => onHover(null)}
      onFocus={() => onHover(route.id)}
      onBlur={() => onHover(null)}
      aria-pressed={selected}
      data-testid={`route-card-${route.id}`}
      sx={{
        display: 'block',
        textAlign: 'left',
        width: '100%',
        p: 1.25,
        borderRadius: 1,
        border: `2px solid ${recommended ? ACCENT : selected || highlighted ? '#475569' : '#CBD5E1'}`,
        background: selected ? '#E0E7FF' : '#fff',
        boxShadow: selected ? `inset 0 0 0 2px ${ACCENT}` : 'none',
        '&.Mui-focusVisible': { outline: `3px solid ${ACCENT}`, outlineOffset: 2 },
      }}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, whiteSpace: 'nowrap' }}>
        <Typography component="span" sx={{ fontWeight: 700 }}>
          Route {route.id}
        </Typography>
        {recommended && <Chip size="small" color="primary" label="Recommended" />}
        {selected && (
          <Typography component="span" variant="caption" sx={{ fontWeight: 700 }}>
            Selected
          </Typography>
        )}
      </Box>
      <Typography variant="body2">
        {formatMiles(route.distance_mi)} · {formatDuration(route.duration_s)}
      </Typography>
      <MilesBar route={route} />
      <Typography variant="body2" sx={{ mt: 0.5 }}>
        Severe {formatMiles(s.severe_mi)} · High {formatMiles(s.high_mi)} · Avg risk{' '}
        {s.avg_risk === null ? '—' : s.avg_risk.toFixed(2)}
      </Typography>
      {s.no_travel_mi > 0 && (
        <Typography variant="body2">No Travel {formatMiles(s.no_travel_mi)}</Typography>
      )}
      {s.unknown_mi >= UNKNOWN_NOTE_MIN_MI && (
        <Typography variant="body2" color="text.secondary">
          {formatMiles(s.unknown_mi)} without forecast
        </Typography>
      )}
    </ButtonBase>
  )
}

export default function RouteCards({ plan, selectedId, hoveredId, onHover, onSelect }: Props) {
  const byId = new Map(plan.routes.map((r) => [r.id, r]))
  const ordered = plan.recommendation.ranked_ids
    .map((id) => byId.get(id))
    .filter((r): r is Route => r !== undefined)
  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
      {ordered.map((route) => (
        <Card
          key={route.id}
          route={route}
          recommended={plan.recommendation.recommended_id === route.id}
          selected={selectedId === route.id}
          highlighted={hoveredId === route.id}
          onHover={onHover}
          onSelect={onSelect}
        />
      ))}
      <Typography variant="caption" sx={{ fontWeight: 700 }}>
        Route colours: weather when the truck gets there
      </Typography>
      <Box
        component="ul"
        aria-label="Level legend"
        sx={{ display: 'flex', flexWrap: 'wrap', gap: 1.25, m: 0, p: 0, listStyle: 'none' }}
      >
        {LEVELS.map((l) => (
          <Typography
            component="li"
            variant="caption"
            key={l.level}
            sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}
          >
            <LevelMarker level={l.level} size={12} />
            {l.label}
          </Typography>
        ))}
      </Box>
    </Box>
  )
}
