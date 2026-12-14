import { screen, waitFor } from '@testing-library/dom'
import { render } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { geocode } from '../api/client'
import { CHICAGO, DENVER, fakeGeocode, fillTrip, pick } from '../testHelpers'
import TripPanel from './TripPanel'

vi.mock('../api/client', async (original) => ({
  ...(await original<typeof import('../api/client')>()),
  geocode: vi.fn(),
}))

type Status = 'idle' | 'pending' | 'success' | 'error'
const setup = (
  status: Status,
  onSearch = vi.fn(),
  extra: Partial<React.ComponentProps<typeof TripPanel>> = {},
) =>
  render(
    <TripPanel
      status={status}
      onSearch={onSearch}
      demo={false}
      onDemoChange={vi.fn()}
      {...extra}
    />,
  )

const find = () => screen.getByRole('button', { name: 'Find routes' })
const load = () => screen.getByLabelText('Load weight (lb)')

beforeEach(() => {
  vi.mocked(geocode).mockReset()
  vi.mocked(geocode).mockImplementation(fakeGeocode)
})

describe('TripPanel', () => {
  it('disables Find routes until the form is valid', async () => {
    setup('idle', vi.fn())
    expect(find()).toBeDisabled()
    await fillTrip()
    expect(find()).toBeEnabled()
  })

  it.each([
    ['-1', false],
    ['80001', false],
    ['1.5', false],
    ['0', true],
    ['80000', true],
  ])('load %s valid=%s', async (value, valid) => {
    setup('idle', vi.fn())
    await fillTrip(value)
    if (valid) expect(find()).toBeEnabled()
    else {
      expect(find()).toBeDisabled()
      expect(load()).toBeInvalid()
    }
  })

  it('blocks a typed but unpicked place', async () => {
    setup('idle', vi.fn())
    await pick('Origin', 'Chi', CHICAGO.label)
    await userEvent.type(screen.getByRole('combobox', { name: 'Destination' }), 'Denver, CO')
    await userEvent.type(load(), '35000')
    expect(find()).toBeDisabled()
    expect(screen.getByText('Pick a suggestion from the list')).toBeInTheDocument()
  })

  it('asks for a suggestion only after the field loses focus', async () => {
    setup('idle')
    await userEvent.type(screen.getByRole('combobox', { name: 'Origin' }), 'Chicago')
    expect(screen.queryByText('Pick a suggestion from the list')).not.toBeInTheDocument()
    await userEvent.tab()
    expect(screen.getByText('Pick a suggestion from the list')).toBeInTheDocument()
  })

  it('shows an inline message and Retry when place search fails', async () => {
    vi.mocked(geocode).mockRejectedValueOnce(new Error('down'))
    setup('idle')
    await userEvent.type(screen.getByRole('combobox', { name: 'Origin' }), 'Chi')
    expect(await screen.findByText(/Place search is unavailable/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(geocode).toHaveBeenCalledTimes(2))
  })

  it('shows server field errors next to the matching inputs', async () => {
    setup('error', vi.fn(), { fieldErrors: { load_lb: ['Too heavy for this route'] } })
    expect(screen.getByText('Too heavy for this route')).toBeInTheDocument()
  })

  it('labels departure with the browser time zone', () => {
    setup('idle')
    expect(screen.getByLabelText('Departure (your time, CST)')).toBeInTheDocument()
  })

  it('does not search before 3 characters', async () => {
    setup('idle', vi.fn())
    await userEvent.type(screen.getByRole('combobox', { name: 'Origin' }), 'Ch')
    await new Promise((r) => setTimeout(r, 400))
    expect(geocode).not.toHaveBeenCalled()
  })

  it('rejects the same place for origin and destination', async () => {
    setup('idle', vi.fn())
    await pick('Origin', 'Chi', CHICAGO.label)
    await pick('Destination', 'Chi', CHICAGO.label)
    await userEvent.type(load(), '35000')
    expect(find()).toBeDisabled()
    expect(screen.getByRole('alert')).toHaveTextContent('at least 1 mi apart')
  })

  it('rejects a departure more than 7 days ahead', async () => {
    setup('idle', vi.fn())
    await fillTrip()
    const far = new Date(Date.now() + 8 * 24 * 3600 * 1000)
    const text = `${far.getFullYear()}-${String(far.getMonth() + 1).padStart(2, '0')}-${String(far.getDate()).padStart(2, '0')}T10:00`
    const input = screen.getByLabelText(/^Departure/)
    input.focus()
    await userEvent.clear(input)
    await userEvent.type(input, text)
    expect(find()).toBeDisabled()
  })

  it('sends departure as UTC ISO and the chosen values', async () => {
    const onSearch = vi.fn()
    setup('idle', onSearch)
    await fillTrip('35,000')
    await userEvent.click(find())
    const req = onSearch.mock.calls[0][0]
    expect(req.departure_utc).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:00Z$/)
    expect(req).toMatchObject({
      origin: CHICAGO,
      destination: DENVER,
      load_lb: 35000,
      interval_mi: 25,
    })
    expect(req.demo).toBeUndefined()
  })

  it('collapses to a summary with Edit after a search', async () => {
    setup('success', vi.fn())
    await fillTrip()
    await userEvent.click(find())
    expect(screen.getByText(/Chicago, IL to Denver, CO/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Edit' }))
    expect(load()).toHaveValue('35000')
  })

  it('runs the demo with valid departure and load kept, and ends it when a place changes', async () => {
    const onSearch = vi.fn()
    const onDemoChange = vi.fn()
    setup('idle', onSearch, { onDemoChange })
    await userEvent.type(load(), '12000')
    await userEvent.click(screen.getByRole('button', { name: 'Try the winter storm demo' }))
    expect(onSearch.mock.calls[0][0]).toMatchObject({ demo: true, load_lb: 12000 })
    expect(onDemoChange).toHaveBeenLastCalledWith(true)
    await userEvent.click(screen.getByRole('button', { name: 'Edit' }))
    await userEvent.type(screen.getByRole('combobox', { name: 'Origin' }), 'x')
    expect(onDemoChange).toHaveBeenLastCalledWith(false)
  })

  it('sends demo: true on every search while the demo is on', async () => {
    const onSearch = vi.fn()
    setup('success', onSearch, { demo: true })
    await fillTrip()
    await userEvent.click(find())
    expect(onSearch.mock.calls[0][0].demo).toBe(true)
  })

  it('shows departure, load and interval in the collapsed summary', async () => {
    setup('success')
    await fillTrip('35000')
    await userEvent.click(find())
    expect(screen.getByText(/35,000 lb · every 25 mi/)).toBeInTheDocument()
  })

  it('posts a demo request with fixed places', async () => {
    const onSearch = vi.fn()
    setup('idle', onSearch)
    await userEvent.click(screen.getByRole('button', { name: 'Try the winter storm demo' }))
    expect(onSearch.mock.calls[0][0]).toMatchObject({ demo: true, interval_mi: 25 })
  })
})
