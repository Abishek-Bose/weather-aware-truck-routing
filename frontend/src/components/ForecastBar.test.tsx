import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { samplePlan } from '../api/fixtures'
import { createHourStore } from '../lib/hourStore'
import ForecastBar, { PLAY_STEP_MS } from './ForecastBar'

const setup = (overrides: Partial<React.ComponentProps<typeof ForecastBar>> = {}) => {
  const store = createHourStore()
  const onMetricChange = vi.fn()
  render(
    <ForecastBar
      routes={samplePlan.routes}
      startUtc="2026-01-13T20:00:00Z"
      store={store}
      metric="risk"
      onMetricChange={onMetricChange}
      heatmapStatus="ready"
      onRetryHeatmap={vi.fn()}
      {...overrides}
    />,
  )
  return { store, onMetricChange }
}

const slider = () => screen.getByRole('slider')

afterEach(() => vi.useRealTimers())

describe('ForecastBar', () => {
  it('labels the shading and exposes aria-valuetext', () => {
    const { store } = setup()
    expect(screen.getByText('Shading: weather at Tue 14:00 CST')).toBeInTheDocument()
    expect(slider()).toHaveAttribute('aria-valuetext', 'Tue 14:00 CST, 0 hours after departure')
    act(() => store.set(6))
    expect(slider()).toHaveAttribute('aria-valuetext', 'Tue 20:00 CST, 6 hours after departure')
  })

  it('moves one hour with the arrows and six with Shift+arrow', async () => {
    const { store } = setup()
    slider().focus()
    await userEvent.keyboard('{ArrowRight}')
    expect(store.get()).toBe(1)
    await userEvent.keyboard('{Shift>}{ArrowRight}{/Shift}')
    expect(store.get()).toBe(7)
    await userEvent.keyboard('{ArrowLeft}')
    expect(store.get()).toBe(6)
  })

  it('plays and pauses with Space on the slider, one hour per 500 ms', async () => {
    const { store } = setup()
    vi.useFakeTimers({ shouldAdvanceTime: true })
    slider().focus()
    await userEvent.keyboard(' ')
    expect(screen.getByRole('button', { name: 'Pause' })).toBeInTheDocument()
    await act(() => vi.advanceTimersByTimeAsync(PLAY_STEP_MS * 3 + 10))
    expect(store.get()).toBe(3)
    await userEvent.keyboard(' ')
    await act(() => vi.advanceTimersByTimeAsync(PLAY_STEP_MS * 3))
    expect(store.get()).toBe(3)
  })

  it('stops at 48', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const { store } = setup()
    act(() => store.set(47))
    await userEvent.click(screen.getByRole('button', { name: 'Play' }))
    await act(() => vi.advanceTimersByTimeAsync(PLAY_STEP_MS * 4))
    expect(store.get()).toBe(48)
    expect(screen.getByRole('button', { name: 'Play' })).toBeInTheDocument()
  })

  it('says in text when some shading is missing', () => {
    setup({ partial: true })
    expect(screen.getByText(/Some shading is missing/)).toBeInTheDocument()
  })

  it('switches the metric', async () => {
    const { onMetricChange } = setup()
    await userEvent.click(screen.getByRole('button', { name: 'Snow' }))
    expect(onMetricChange).toHaveBeenCalledWith('snow')
  })

  it('shows the empty state before a plan, and an inline error with Retry', async () => {
    const { unmount } = render(
      <ForecastBar
        routes={[]}
        startUtc={null}
        store={createHourStore()}
        metric="risk"
        onMetricChange={vi.fn()}
        heatmapStatus="idle"
        onRetryHeatmap={vi.fn()}
      />,
    )
    expect(screen.getByText(/available after you find routes/)).toBeInTheDocument()
    unmount()
    const onRetry = vi.fn()
    setup({ heatmapStatus: 'error', onRetryHeatmap: onRetry })
    expect(screen.getByRole('alert')).toHaveTextContent('Weather shading unavailable')
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(onRetry).toHaveBeenCalled()
  })
})
