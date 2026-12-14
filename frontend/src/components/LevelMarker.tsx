import type { Level } from '../api/types'
import { levelMeta } from '../lib/levels'

interface Props {
  level: Level
  size?: number
}

/** Shape-coded marker; the level name is always shown next to it, so colour is never alone. */
export default function LevelMarker({ level, size = 14 }: Props) {
  const { color, shape } = levelMeta(level)
  return (
    <svg width={size} height={size} viewBox="0 0 14 14" aria-hidden="true" focusable="false">
      {shape === 'dot' && <circle cx="7" cy="7" r="5" fill={color} />}
      {shape === 'ring' && (
        <circle cx="7" cy="7" r="5" fill="none" stroke={color} strokeWidth="2.5" />
      )}
      {shape === 'double-ring' && (
        <>
          <circle cx="7" cy="7" r="6" fill="none" stroke={color} strokeWidth="1.5" />
          <circle cx="7" cy="7" r="3" fill="none" stroke={color} strokeWidth="1.5" />
        </>
      )}
      {shape === 'cross' && (
        <>
          <circle cx="7" cy="7" r="6" fill={color} />
          <path d="M4.5 4.5l5 5m0-5l-5 5" stroke="#fff" strokeWidth="1.6" strokeLinecap="round" />
        </>
      )}
      {shape === 'dashed' && (
        <circle
          cx="7"
          cy="7"
          r="5.5"
          fill="none"
          stroke={color}
          strokeWidth="1.8"
          strokeDasharray="2.5 2"
        />
      )}
    </svg>
  )
}
