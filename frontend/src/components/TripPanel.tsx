import Box from '@mui/material/Box'
import Button from '@mui/material/Button'
import Link from '@mui/material/Link'
import TextField from '@mui/material/TextField'
import ToggleButton from '@mui/material/ToggleButton'
import ToggleButtonGroup from '@mui/material/ToggleButtonGroup'
import Typography from '@mui/material/Typography'
import { useImperativeHandle, useState, type Ref } from 'react'
import type { Interval, Place, PlanRequest } from '../api/types'
import { formatLocalTime, browserZoneName } from '../lib/format'
import { DEMO_DESTINATION, DEMO_LOAD, DEMO_ORIGIN } from '../lib/demo'
import {
  defaultDeparture,
  departureRange,
  parseLoad,
  toLocalInput,
  toUtcIso,
  validateDeparture,
  validateLoad,
  validatePlaces,
} from '../lib/validation'
import PlaceField from './PlaceField'

const browserZone = Intl.DateTimeFormat().resolvedOptions().timeZone

export interface TripPanelHandle {
  /** The request for the current form values, or null while the form is invalid. */
  currentRequest: () => PlanRequest | null
}

interface Props {
  status: 'idle' | 'pending' | 'success' | 'error'
  onSearch: (req: PlanRequest) => void
  demo: boolean
  onDemoChange: (demo: boolean) => void
  fieldErrors?: Record<string, string[]>
  now?: () => Date
  ref?: Ref<TripPanelHandle>
}

export default function TripPanel({
  status,
  onSearch,
  demo,
  onDemoChange,
  fieldErrors = {},
  now = () => new Date(),
  ref,
}: Props) {
  const [origin, setOrigin] = useState<Place | null>(null)
  const [destination, setDestination] = useState<Place | null>(null)
  const [departure, setDeparture] = useState(() => defaultDeparture(now()))
  const [load, setLoad] = useState('')
  const [interval, setIntervalMi] = useState<Interval>(25)
  const [editing, setEditing] = useState(true)

  const loadError = load === '' ? null : validateLoad(load)
  const departureError = validateDeparture(departure, now())
  const placesError = validatePlaces(origin, destination)
  const loadValid = load !== '' && !loadError
  const valid =
    origin !== null && destination !== null && loadValid && !departureError && !placesError

  // Changing a place ends the demo: from then on the searches are real.
  const pickOrigin = (place: Place | null) => {
    setOrigin(place)
    onDemoChange(false)
  }
  const pickDestination = (place: Place | null) => {
    setDestination(place)
    onDemoChange(false)
  }

  const buildRequest = (intervalMi: Interval, isDemo: boolean): PlanRequest | null =>
    valid && origin && destination
      ? {
          origin,
          destination,
          departure_utc: toUtcIso(departure),
          load_lb: parseLoad(load),
          interval_mi: intervalMi,
          ...(isDemo ? { demo: true } : {}),
        }
      : null

  useImperativeHandle(ref, () => ({ currentRequest: () => buildRequest(interval, demo) }))

  const submit = (req: PlanRequest) => {
    setEditing(false)
    onSearch(req)
  }

  // The demo keeps the user's departure and load when they are valid, else uses defaults.
  const runDemo = () => {
    const when = departureError ? defaultDeparture(now()) : departure
    const lb = loadValid ? load : DEMO_LOAD
    setOrigin(DEMO_ORIGIN)
    setDestination(DEMO_DESTINATION)
    setDeparture(when)
    setLoad(lb)
    onDemoChange(true)
    submit({
      origin: DEMO_ORIGIN,
      destination: DEMO_DESTINATION,
      departure_utc: toUtcIso(when),
      load_lb: parseLoad(lb),
      interval_mi: interval,
      demo: true,
    })
  }

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault()
    const req = buildRequest(interval, demo)
    if (req) submit(req)
  }

  // FR-4: after a successful plan, a new interval re-runs it.
  const changeInterval = (next: Interval) => {
    setIntervalMi(next)
    const req = status === 'success' ? buildRequest(next, demo) : null
    if (req) submit(req)
  }

  const showForm = editing || status === 'error'
  if (!showForm && origin && destination) {
    return (
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
        <Box sx={{ flex: 1 }}>
          <Typography variant="body2">
            {origin.label} to {destination.label}
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Departs {formatLocalTime(toUtcIso(departure), browserZone)} ·{' '}
            {parseLoad(load).toLocaleString('en-US')} lb · every {interval} mi
          </Typography>
        </Box>
        <Button size="small" onClick={() => setEditing(true)}>
          Edit
        </Button>
      </Box>
    )
  }

  const { min, max } = departureRange(now())
  const busy = status === 'pending'
  return (
    <Box component="form" onSubmit={handleSubmit} noValidate sx={{ display: 'grid', gap: 1.5 }}>
      <PlaceField
        label="Origin"
        value={origin}
        onChange={pickOrigin}
        serverError={fieldErrors.origin?.[0]}
      />
      <PlaceField
        label="Destination"
        value={destination}
        onChange={pickDestination}
        serverError={fieldErrors.destination?.[0]}
      />
      {placesError && (
        <Typography role="alert" variant="body2" color="error">
          {placesError}
        </Typography>
      )}
      <TextField
        size="small"
        type="datetime-local"
        label={`Departure (your time, ${browserZoneName(now())})`}
        value={departure}
        onChange={(e) => setDeparture(e.target.value)}
        slotProps={{
          inputLabel: { shrink: true },
          htmlInput: { min: toLocalInput(min), max: toLocalInput(max) },
        }}
        error={Boolean(departureError || fieldErrors.departure_utc)}
        helperText={departureError ?? fieldErrors.departure_utc?.[0]}
      />
      <TextField
        size="small"
        label="Load weight (lb)"
        value={load}
        onChange={(e) => setLoad(e.target.value)}
        slotProps={{ htmlInput: { inputMode: 'numeric' } }}
        error={Boolean(loadError || fieldErrors.load_lb)}
        helperText={loadError ?? fieldErrors.load_lb?.[0] ?? 'Whole pounds, 0 to 80,000'}
      />
      <Box>
        <Typography id="interval-label" variant="caption" color="text.secondary">
          Checkpoint interval
        </Typography>
        <ToggleButtonGroup
          exclusive
          fullWidth
          size="small"
          value={interval}
          aria-labelledby="interval-label"
          onChange={(_, next: Interval | null) => next && changeInterval(next)}
        >
          {([10, 25, 50] as const).map((mi) => (
            <ToggleButton key={mi} value={mi}>
              {mi} mi
            </ToggleButton>
          ))}
        </ToggleButtonGroup>
      </Box>
      <Button type="submit" variant="contained" disabled={!valid || busy}>
        Find routes
      </Button>
      <Link component="button" type="button" variant="body2" onClick={runDemo}>
        Try the winter storm demo
      </Link>
    </Box>
  )
}
