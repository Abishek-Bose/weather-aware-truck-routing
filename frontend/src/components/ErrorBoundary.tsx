import Box from '@mui/material/Box'
import Button from '@mui/material/Button'
import Typography from '@mui/material/Typography'
import { Component, type ReactNode } from 'react'

interface State {
  failed: boolean
}

/** Last line of defence: a render error shows a message and Reload, never a blank page. */
export default class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { failed: false }

  static getDerivedStateFromError(): State {
    return { failed: true }
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <Box role="alert" sx={{ p: 3, display: 'grid', gap: 1.5, justifyItems: 'start' }}>
        <Typography component="h1" variant="h6" sx={{ fontWeight: 700 }}>
          Something went wrong
        </Typography>
        <Typography variant="body2">The app hit an unexpected error.</Typography>
        <Button variant="contained" onClick={() => window.location.reload()}>
          Reload
        </Button>
      </Box>
    )
  }
}
