import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { screen } from '@testing-library/dom'
import type { ReactElement } from 'react'
import type { Place } from './api/types'

export const CHICAGO: Place = { label: 'Chicago, IL', lat: 41.8781, lon: -87.6298 }
export const DENVER: Place = { label: 'Denver, CO', lat: 39.7392, lon: -104.9903 }

/** Geocoder stand-in: matches places by label prefix. */
export const fakeGeocode = async (q: string) =>
  [CHICAGO, DENVER].filter((p) => p.label.toLowerCase().startsWith(q.toLowerCase()))

export function renderWithClient(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } })
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>)
}

export async function pick(label: string, typed: string, option: string) {
  const input = screen.getByRole('combobox', { name: label })
  await userEvent.type(input, typed)
  await userEvent.click(await screen.findByRole('option', { name: option }))
}

export async function fillTrip(load = '35000') {
  await pick('Origin', 'Chi', CHICAGO.label)
  await pick('Destination', 'Den', DENVER.label)
  await userEvent.type(screen.getByLabelText('Load weight (lb)'), load)
}
