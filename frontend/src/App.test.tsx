import { screen, waitFor } from '@testing-library/dom'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { ApiRequestError, geocode, getHeatmap, postPlan } from './api/client'
import { sampleHeatmap, samplePlan as plan } from './api/fixtures'
import type { PlanResponse } from './api/types'
import { announcement } from './lib/announce'
import { fakeGeocode, fillTrip, renderWithClient } from './testHelpers'

vi.mock('./api/client', async (original) => ({
  ...(await original<typeof import('./api/client')>()),
  geocode: vi.fn(),
  postPlan: vi.fn(),
  getHeatmap: vi.fn(),
}))

const renders = vi.hoisted(() => ({ cards: 0 }))
vi.mock('./components/RouteCards', async (original) => {
  const Real = (await original<typeof import('./components/RouteCards')>()).default
  return {
    default: (props: React.ComponentProps<typeof Real>) => {
      renders.cards += 1
      return <Real {...props} />
    },
  }
})

vi.mock('./components/MapView', () => ({ default: () => null }))

const find = () => screen.getByRole('button', { name: 'Find routes' })

beforeEach(() => {
  vi.mocked(geocode).mockReset()
  vi.mocked(geocode).mockImplementation(fakeGeocode)
  vi.mocked(postPlan).mockReset()
  vi.mocked(getHeatmap).mockReset()
  vi.mocked(getHeatmap).mockResolvedValue(sampleHeatmap)
})

describe('App', () => {
  it('shows the empty state and the title', () => {
    renderWithClient(<App />)
    expect(
      screen.getByRole('heading', { level: 1, name: 'Weather-aware truck routing' }),
    ).toBeInTheDocument()
    expect(screen.getByText(/Enter a trip/)).toBeInTheDocument()
  })

  it('shows loading, then the banner, cards and an announcement', async () => {
    let resolve: (p: PlanResponse) => void = () => {}
    vi.mocked(postPlan).mockReturnValue(new Promise((r) => (resolve = r)))
    renderWithClient(<App />)
    await fillTrip()
    await userEvent.click(find())
    expect(screen.getByText('Finding routes')).toBeInTheDocument()
    resolve(plan)
    expect(await screen.findByText('Recommended: Route B')).toBeInTheDocument()
    expect(screen.getAllByTestId(/route-card-/)).toHaveLength(3)
    expect(screen.getAllByRole('status').map((n) => n.textContent)).toContain(
      '3 routes found, Route B recommended',
    )
  })

  it('shows the Demo data chip for a demo plan', async () => {
    vi.mocked(postPlan).mockResolvedValue({ ...plan, demo: true })
    renderWithClient(<App />)
    await userEvent.click(screen.getByRole('button', { name: 'Try the winter storm demo' }))
    expect(await screen.findByText('Demo data')).toBeInTheDocument()
  })

  it('keeps form values on error and Retry re-posts the same request', async () => {
    vi.mocked(postPlan)
      .mockRejectedValueOnce(new ApiRequestError(504, { error: 'Weather service timed out' }))
      .mockResolvedValueOnce(plan)
    renderWithClient(<App />)
    await fillTrip()
    await userEvent.click(find())
    expect(await screen.findByText('Weather service timed out')).toBeInTheDocument()
    expect(screen.getByLabelText('Load weight (lb)')).toHaveValue('35000')
    expect(screen.getByRole('combobox', { name: 'Origin' })).toHaveValue('Chicago, IL')

    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText('Recommended: Route B')).toBeInTheDocument()
    expect(postPlan).toHaveBeenCalledTimes(2)
    expect(vi.mocked(postPlan).mock.calls[1][0]).toEqual(vi.mocked(postPlan).mock.calls[0][0])
    await waitFor(() => expect(screen.queryByText('Weather service timed out')).toBeNull())
  })
})

describe('demo and retry', () => {
  it('shows the Demo chip until Leave demo is clicked', async () => {
    vi.mocked(postPlan).mockResolvedValue({ ...plan, demo: true })
    renderWithClient(<App />)
    await userEvent.click(screen.getByRole('button', { name: 'Try the winter storm demo' }))
    expect(await screen.findByText('Demo data')).toBeInTheDocument()
    expect(screen.getAllByTestId(/route-card-/)).toHaveLength(3)
    await userEvent.click(screen.getByRole('button', { name: 'Leave demo' }))
    expect(screen.queryByText('Demo data')).not.toBeInTheDocument()
    // Back to the empty state: no storm plan, banner or cards, and a fresh open form.
    expect(screen.queryAllByTestId(/route-card-/)).toHaveLength(0)
    expect(screen.queryByTestId('recommendation-banner')).not.toBeInTheDocument()
    expect(screen.getByText(/Enter a trip/)).toBeInTheDocument()
    expect(screen.getByLabelText('Load weight (lb)')).toHaveValue('')
    expect(screen.getByRole('combobox', { name: 'Origin' })).toHaveValue('')
  })

  it('Retry re-sends the edited form values', async () => {
    vi.mocked(postPlan)
      .mockRejectedValueOnce(new ApiRequestError(500, { error: 'Weather service down' }))
      .mockResolvedValueOnce(plan)
    renderWithClient(<App />)
    await fillTrip('35000')
    await userEvent.click(find())
    await screen.findByText('Weather service down')
    const loadInput = screen.getByLabelText('Load weight (lb)')
    await userEvent.clear(loadInput)
    await userEvent.type(loadInput, '20000')
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(postPlan).toHaveBeenCalledTimes(2))
    expect(vi.mocked(postPlan).mock.calls[1][0]).toMatchObject({ load_lb: 20000 })
  })
})

describe('interval change', () => {
  it('re-posts the plan with the new interval after a successful search', async () => {
    vi.mocked(postPlan).mockResolvedValue(plan)
    renderWithClient(<App />)
    await fillTrip()
    await userEvent.click(find())
    await screen.findByText('Recommended: Route B')
    await userEvent.click(screen.getByRole('button', { name: 'Edit' }))
    await userEvent.click(screen.getByRole('button', { name: '50 mi' }))
    await waitFor(() => expect(postPlan).toHaveBeenCalledTimes(2))
    expect(vi.mocked(postPlan).mock.calls[1][0]).toMatchObject({ interval_mi: 50 })
  })

  it('does not post before the first successful search', async () => {
    renderWithClient(<App />)
    await userEvent.click(screen.getByRole('button', { name: '10 mi' }))
    expect(postPlan).not.toHaveBeenCalled()
  })
})

describe('announcement', () => {
  it('covers recommended, no safe route and insufficient forecast', () => {
    expect(announcement(plan)).toBe('3 routes found, Route B recommended')
    const rec = plan.recommendation
    expect(
      announcement({
        ...plan,
        recommendation: { ...rec, recommended_id: null, no_safe_route: true },
      }),
    ).toBe('3 routes found, do not depart at this time')
    expect(announcement({ ...plan, recommendation: { ...rec, recommended_id: null } })).toBe(
      '3 routes found, not enough forecast to recommend a route',
    )
  })
})

describe('scrubbing the forecast hour', () => {
  const showPlan = async () => {
    vi.mocked(postPlan).mockResolvedValue(plan)
    renderWithClient(<App />)
    await fillTrip()
    await userEvent.click(find())
    await screen.findByText('Recommended: Route B')
    await waitFor(() => expect(getHeatmap).toHaveBeenCalledTimes(1))
  }

  it('fetches the heatmap once for the plan id, with no request on hour change', async () => {
    await showPlan()
    expect(vi.mocked(getHeatmap).mock.calls[0][0]).toBe(plan.plan_id)
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    ;(await screen.findByRole('slider')).focus()
    await userEvent.keyboard('{ArrowRight}{ArrowRight}{ArrowRight}')
    expect(screen.getByText(/Shading: weather at/)).toBeInTheDocument()
    expect(fetchSpy).not.toHaveBeenCalled()
    expect(getHeatmap).toHaveBeenCalledTimes(1)
    expect(postPlan).toHaveBeenCalledTimes(1)
    fetchSpy.mockRestore()
  })

  it('does not re-render the route cards while the hour changes', async () => {
    await showPlan()
    const before = renders.cards
    ;(await screen.findByRole('slider')).focus()
    for (let i = 0; i < 10; i++) await userEvent.keyboard('{ArrowRight}')
    expect(screen.getByRole('slider')).toHaveAttribute('aria-valuenow', '10')
    expect(renders.cards).toBe(before)
  })

  it('keeps the routes and shows a note with Retry when the heatmap fails', async () => {
    vi.mocked(getHeatmap).mockRejectedValueOnce(new ApiRequestError(500, { error: 'down' }))
    vi.mocked(postPlan).mockResolvedValue(plan)
    renderWithClient(<App />)
    await fillTrip()
    await userEvent.click(find())
    expect(await screen.findByText(/Weather shading unavailable/)).toBeInTheDocument()
    expect(screen.getByText('Recommended: Route B')).toBeInTheDocument()
    await userEvent.click(screen.getAllByRole('button', { name: 'Retry' }).at(-1)!)
    await waitFor(() => expect(getHeatmap).toHaveBeenCalledTimes(2))
  })
})
