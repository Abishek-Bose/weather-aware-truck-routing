export function formatMiles(miles: number): string {
  return `${miles.toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 })} mi`
}

export function formatDuration(seconds: number): string {
  const total = Math.round(seconds / 60)
  const hours = Math.floor(total / 60)
  const minutes = total % 60
  return hours === 0 ? `${minutes} min` : `${hours} h ${minutes} min`
}

/** Local time at a place, for example "Tue 14:00 CST". Falls back to UTC. */
export function formatLocalTime(isoUtc: string, tz: string | null): string {
  const date = new Date(isoUtc)
  const build = (timeZone: string) =>
    new Intl.DateTimeFormat('en-US', {
      timeZone,
      weekday: 'short',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
      timeZoneName: 'short',
    }).formatToParts(date)
  let parts
  try {
    parts = build(tz ?? 'UTC')
  } catch {
    parts = build('UTC')
  }
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? ''
  return `${get('weekday')} ${get('hour')}:${get('minute')} ${get('timeZoneName')}`
}

/** Short name of the browser's time zone at a moment, for example "CST". */
export function browserZoneName(date: Date): string {
  const part = new Intl.DateTimeFormat('en-US', { timeZoneName: 'short' })
    .formatToParts(date)
    .find((p) => p.type === 'timeZoneName')
  return part?.value ?? 'local time'
}
