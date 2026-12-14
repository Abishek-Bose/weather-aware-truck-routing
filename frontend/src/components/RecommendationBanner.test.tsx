import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { insufficientPlan, noSafePlan, samplePlan, twoRoutesPlan } from '../api/fixtures'
import type { PlanResponse } from '../api/types'
import RecommendationBanner from './RecommendationBanner'

const banner = (plan: PlanResponse, onRetry = vi.fn()) =>
  render(<RecommendationBanner recommendation={plan.recommendation} onRetry={onRetry} />)

describe('RecommendationBanner', () => {
  it('explains an insufficient forecast with the coverage and what to do, not the title again', () => {
    render(
      <RecommendationBanner
        recommendation={insufficientPlan.recommendation}
        onRetry={vi.fn()}
        bestCoverage={0.42}
        notes={['Weather is partly unavailable right now. Try again in a minute.']}
      />,
    )
    const title = 'Not enough forecast to recommend a route'
    expect(screen.getAllByText(title)).toHaveLength(1)
    expect(
      screen.getByText(/Only 42% of the best route has a forecast. Try again in a minute./),
    ).toBeInTheDocument()
    expect(screen.getByText(/Weather is partly unavailable/)).toBeInTheDocument()
  })

  it('shows plan notes in the banner', () => {
    render(
      <RecommendationBanner
        recommendation={twoRoutesPlan.recommendation}
        onRetry={vi.fn()}
        notes={twoRoutesPlan.notes}
      />,
    )
    expect(screen.getByText('Only 2 distinct routes found')).toBeInTheDocument()
  })

  it('shows the recommended route and the reason', () => {
    banner(samplePlan)
    expect(screen.getByText('Recommended: Route B')).toBeInTheDocument()
    expect(screen.getByText(/Route B has no Severe miles/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  })

  it('shows do not depart when no route is safe', () => {
    banner(noSafePlan)
    expect(screen.getByText('Do not depart at this time')).toBeInTheDocument()
    expect(screen.queryByText(/Recommended:/)).not.toBeInTheDocument()
  })

  it('shows a grey message with Retry when the forecast is insufficient', async () => {
    const onRetry = vi.fn()
    banner(insufficientPlan, onRetry)
    expect(screen.getByText('Not enough forecast to recommend a route')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(onRetry).toHaveBeenCalledOnce()
  })
})
