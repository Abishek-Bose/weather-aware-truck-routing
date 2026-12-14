import { createTheme } from '@mui/material/styles'
import type { Level } from './api/types'

// Level colours are used for markers, bars and chip borders only. Level text keeps the
// normal text colour so contrast meets WCAG 2.1 AA.
export const LEVEL_COLORS: Record<Level, string> = {
  Low: '#16A34A',
  Moderate: '#CA8A04',
  High: '#EA580C',
  Severe: '#DC2626',
  'No Travel': '#7E22CE',
  Unknown: '#94A3B8',
}

export const ACCENT = '#1D4ED8'
export const TEXT = '#0F172A'
export const MUTED_TEXT = '#475569'

export const visuallyHidden = {
  position: 'absolute',
  width: 1,
  height: 1,
  overflow: 'hidden',
  clip: 'rect(0 0 0 0)',
} as const

export const theme = createTheme({
  // MUI 9 makes the keyboard focus ring opt-in: 2 px ring in the accent colour.
  focusVisible: true,
  palette: {
    primary: { main: ACCENT },
    text: { primary: TEXT, secondary: MUTED_TEXT },
    background: { default: '#F8FAFC' },
  },
  typography: { fontFamily: 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif' },
  components: {
    MuiCssBaseline: {
      styleOverrides: { body: { fontVariantNumeric: 'tabular-nums' } },
    },
    MuiButtonBase: { defaultProps: { disableRipple: true } },
  },
})
