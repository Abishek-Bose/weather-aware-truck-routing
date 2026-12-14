import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { samplePlan as plan, twoRoutesPlan } from '../api/fixtures'
import type { PlanResponse } from '../api/types'
import RouteCards from './RouteCards'

const renderCards = (p: PlanResponse = plan, handlers = { onHover: vi.fn(), onSelect: vi.fn() }) =>
  render(<RouteCards plan={p} selectedId={null} hoveredId={null} {...handlers} />)

const withUnknown = (miles: number): PlanResponse => ({
  ...plan,
  routes: plan.routes.map((r) =>
    r.id === 'B' ? { ...r, summary: { ...r.summary, unknown_mi: miles } } : r,
  ),
})

describe('RouteCards', () => {
  it('follows ranked_ids order and marks only the recommended card', () => {
    renderCards()
    const cards = screen.getAllByTestId(/route-card-/)
    expect(cards.map((c) => c.dataset.testid)).toEqual([
      'route-card-B',
      'route-card-A',
      'route-card-C',
    ])
    expect(screen.getAllByText('Recommended')).toHaveLength(1)
    expect(within(cards[0]).getByText('Recommended')).toBeInTheDocument()
  })

  it('shows distance, drive time, Severe and High miles and average risk', () => {
    renderCards()
    const a = screen.getByTestId('route-card-A')
    expect(within(a).getByText(/1,004\.2 mi · 15 h 22 min/)).toBeInTheDocument()
    expect(within(a).getByText(/Severe 24\.0 mi · High 80\.0 mi/)).toBeInTheDocument()
  })

  it('lists miles per level in the bar label', () => {
    renderCards()
    const card = within(screen.getByTestId('route-card-A'))
    expect(
      card.getByText(/Low 700\.0 mi, Moderate 150\.0 mi, High 80\.0 mi, Severe 24\.0 mi/),
    ).toBeInTheDocument()
  })

  it('keeps Route X and its badge on one line, apart from distance and time', () => {
    renderCards()
    const card = screen.getByTestId('route-card-B')
    const title = within(card).getByText('Route B')
    expect(title.parentElement).toHaveStyle({ whiteSpace: 'nowrap' })
    expect(title.parentElement).not.toHaveTextContent(/mi/)
  })

  it('names the card by its content and marks the selected one', () => {
    render(
      <RouteCards
        plan={plan}
        selectedId="A"
        hoveredId={null}
        onHover={vi.fn()}
        onSelect={vi.fn()}
      />,
    )
    expect(screen.getByRole('button', { name: /^Route A/ })).toHaveAttribute('aria-pressed', 'true')
    expect(within(screen.getByTestId('route-card-A')).getByText('Selected')).toBeInTheDocument()
    expect(within(screen.getByTestId('route-card-B')).queryByText('Selected')).toBeNull()
  })

  it('shows the no-forecast note from 0.05 mi but not at 0.04 mi', () => {
    const { unmount } = renderCards(withUnknown(0.05))
    const b = () => within(screen.getByTestId('route-card-B'))
    expect(b().getByText(/mi without forecast/)).toBeInTheDocument()
    unmount()
    renderCards(withUnknown(0.04))
    expect(b().queryByText(/without forecast/)).not.toBeInTheDocument()
  })

  it('shows a dash for a null average risk', () => {
    const p: PlanResponse = {
      ...plan,
      routes: plan.routes.map((r) =>
        r.id === 'C' ? { ...r, summary: { ...r.summary, avg_risk: null } } : r,
      ),
    }
    renderCards(p)
    expect(within(screen.getByTestId('route-card-C')).getByText(/Avg risk —/)).toBeInTheDocument()
  })

  it('calls onHover and onSelect', async () => {
    const handlers = { onHover: vi.fn(), onSelect: vi.fn() }
    renderCards(plan, handlers)
    const a = screen.getByTestId('route-card-A')
    await userEvent.hover(a)
    expect(handlers.onHover).toHaveBeenCalledWith('A')
    await userEvent.unhover(a)
    expect(handlers.onHover).toHaveBeenLastCalledWith(null)
    await userEvent.click(a)
    expect(handlers.onSelect).toHaveBeenCalledWith('A')
  })

  it('shows two cards when fewer than 3 routes are found', () => {
    renderCards(twoRoutesPlan)
    expect(screen.getAllByTestId(/route-card-/)).toHaveLength(2)
  })
})
