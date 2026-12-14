import Autocomplete from '@mui/material/Autocomplete'
import Button from '@mui/material/Button'
import TextField from '@mui/material/TextField'
import { useEffect, useState } from 'react'
import { geocode } from '../api/client'
import type { Place } from '../api/types'

export const MIN_QUERY_CHARS = 3
export const DEBOUNCE_MS = 300

interface Props {
  label: string
  value: Place | null
  onChange: (place: Place | null) => void
  serverError?: string // validation message from the API for this field
}

export default function PlaceField({ label, value, onChange, serverError }: Props) {
  const [input, setInput] = useState(value?.label ?? '')
  const [options, setOptions] = useState<Place[]>([])
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0) // bumped by Retry to search again
  const [blurred, setBlurred] = useState(false)

  // A typed but unpicked place never counts: only a chosen suggestion sets `value`.
  const query = input.trim()
  useEffect(() => {
    if (query.length < MIN_QUERY_CHARS || value?.label === input) return
    const controller = new AbortController()
    const timer = setTimeout(() => {
      geocode(query, controller.signal)
        .then((found) => {
          setOptions(found)
          setFailed(false)
        })
        .catch(() => {
          if (!controller.signal.aborted) {
            setOptions([])
            setFailed(true)
          }
        })
    }, DEBOUNCE_MS)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [query, input, value, attempt])

  // Ask for a suggestion only once the user leaves the field with unpicked text.
  const unpicked = blurred && query.length > 0 && value === null
  return (
    <Autocomplete<Place>
      size="small"
      value={value}
      inputValue={input}
      options={options}
      filterOptions={(o) => o}
      clearOnBlur={false}
      getOptionLabel={(o) => o.label}
      isOptionEqualToValue={(a, b) => a.lat === b.lat && a.lon === b.lon}
      noOptionsText={query.length < MIN_QUERY_CHARS ? 'Type at least 3 characters' : 'No matches'}
      onInputChange={(_, text, reason) => {
        setInput(text)
        if (reason === 'input') onChange(null)
      }}
      onChange={(_, place) => onChange(place)}
      renderInput={(params) => (
        <TextField
          {...params}
          label={label}
          onBlur={() => setBlurred(true)}
          error={unpicked || failed || Boolean(serverError)}
          helperText={
            failed ? (
              <>
                Place search is unavailable{' '}
                <Button size="small" onClick={() => setAttempt((n) => n + 1)}>
                  Retry
                </Button>
              </>
            ) : unpicked ? (
              'Pick a suggestion from the list'
            ) : (
              serverError
            )
          }
        />
      )}
    />
  )
}
