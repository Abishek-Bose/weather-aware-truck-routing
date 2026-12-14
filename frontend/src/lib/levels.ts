import type { Level, RouteSummary } from '../api/types'
import { LEVEL_COLORS } from '../theme'

export type MarkerShape = 'dot' | 'ring' | 'double-ring' | 'cross' | 'dashed'

export interface LevelMeta {
  level: Level
  color: string
  label: string
  shape: MarkerShape
  milesKey: keyof RouteSummary
}

export const LEVELS: LevelMeta[] = [
  { level: 'Low', color: LEVEL_COLORS.Low, label: 'Low', shape: 'dot', milesKey: 'low_mi' },
  {
    level: 'Moderate',
    color: LEVEL_COLORS.Moderate,
    label: 'Moderate',
    shape: 'dot',
    milesKey: 'moderate_mi',
  },
  { level: 'High', color: LEVEL_COLORS.High, label: 'High', shape: 'ring', milesKey: 'high_mi' },
  {
    level: 'Severe',
    color: LEVEL_COLORS.Severe,
    label: 'Severe',
    shape: 'double-ring',
    milesKey: 'severe_mi',
  },
  {
    level: 'No Travel',
    color: LEVEL_COLORS['No Travel'],
    label: 'No Travel',
    shape: 'cross',
    milesKey: 'no_travel_mi',
  },
  {
    level: 'Unknown',
    color: LEVEL_COLORS.Unknown,
    label: 'Unknown',
    shape: 'dashed',
    milesKey: 'unknown_mi',
  },
]

export const levelMeta = (level: Level): LevelMeta =>
  LEVELS.find((l) => l.level === level) as LevelMeta
