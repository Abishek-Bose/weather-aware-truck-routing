import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { samplePlan } from '../api/fixtures'
import CheckpointList from './CheckpointList'

const route = samplePlan.routes[1]

describe('CheckpointList', () => {
  it('is collapsed by default and opens with a button', async () => {
    render(<CheckpointList route={route} />)
    const button = screen.getByRole('button', { name: /checkpoints for Route B/ })
    expect(button).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('list')).not.toBeInTheDocument()
    await userEvent.click(button)
    expect(button).toHaveAttribute('aria-expanded', 'true')
    const rows = within(screen.getByRole('list')).getAllByRole('listitem')
    expect(rows).toHaveLength(route.checkpoints.length)
    expect(rows[0]).toHaveTextContent('0.0 mi')
    expect(rows[0]).toHaveTextContent(/CST|UTC/)
    expect(rows[0]).toHaveTextContent(route.checkpoints[0].levels.overall)
    expect(rows[0]).toHaveTextContent(route.checkpoints[0].reason)
  })
})
