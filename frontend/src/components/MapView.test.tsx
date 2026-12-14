import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest'
import { sampleHeatmap, samplePlan } from '../api/fixtures'
import { buildColorBuffers } from '../lib/heatmap'
import { createHourStore } from '../lib/hourStore'
import type { Layer } from '@deck.gl/core'
import MapView from './MapView'

const captured: { layers: Layer[] } = { layers: [] }

vi.mock('react-map-gl/maplibre', () => ({
  Map: ({
    children,
    onClick,
    onError,
    onMouseOut,
  }: {
    children: React.ReactNode
    onClick: () => void
    onMouseOut: () => void
    onError: (e: { error: Error }) => void
  }) => (
    <div data-testid="map">
      <button onClick={onClick}>map click</button>
      <button onClick={onMouseOut}>mouse out</button>
      <button onClick={() => onError({ error: new Error('Failed to initialize WebGL') })}>
        webgl error
      </button>
      <button
        onClick={() => onError({ error: Object.assign(new Error('tile 404'), { sourceId: 'x' }) })}
      >
        tile error
      </button>
      {children}
    </div>
  ),
  useControl: (factory: () => unknown) => {
    factory() // so the test can see the overlay options
    return { setProps: (p: { layers: Layer[] }) => (captured.layers = p.layers) }
  },
}))
const overlayOptions = vi.hoisted(() => ({ last: undefined as unknown }))
vi.mock('@deck.gl/mapbox', () => ({
  MapboxOverlay: class {
    constructor(options: unknown) {
      overlayOptions.last = options
    }
  },
}))
vi.mock('maplibre-gl/dist/maplibre-gl.css', () => ({}))

const store = createHourStore()

const renderMap = (withHeatmap = false) =>
  render(
    <MapView
      routes={samplePlan.routes}
      recommendedId="B"
      selectedId={null}
      hoveredId={null}
      onHover={vi.fn()}
      onSelect={vi.fn()}
      heatmap={withHeatmap ? sampleHeatmap : undefined}
      metric="risk"
      hourStore={store}
      fitTick={0}
    />,
  )

const layer = (id: string) => captured.layers.find((l) => l.id === id)!
const datum = () => ({ routeId: 'B', checkpoint: samplePlan.routes[1].checkpoints[2] })

beforeEach(() => {
  captured.layers = []
})

type Data = { length: number; attributes: { getFillColor: { value: Uint8Array } } }

describe('heatmap and trucks', () => {
  it('draws the heatmap below the routes and swaps only the colour buffer per hour', () => {
    store.set(0)
    renderMap(true)
    expect(captured.layers[0].id).toBe('heatmap')
    expect(captured.layers.findIndex((l) => l.id === 'route-stretches')).toBeGreaterThan(0)
    const buffers = buildColorBuffers(sampleHeatmap, 'risk')
    const colors = () =>
      (layer('heatmap').props.data as unknown as Data).attributes.getFillColor.value
    expect(Array.from(colors())).toEqual(Array.from(buffers[0]))
    act(() => store.set(7))
    expect(Array.from(colors())).toEqual(Array.from(buffers[7]))
    act(() => store.set(0))
  })

  it('fades the heatmap in to a layer opacity of 0.45^2.2, which deck draws as 0.45', async () => {
    vi.useFakeTimers()
    onTestFinished(() => void vi.useRealTimers())
    store.set(0)
    renderMap(true)
    expect(layer('heatmap').props.opacity).toBe(0)
    await act(() => vi.advanceTimersByTimeAsync(1500))
    expect(layer('heatmap').props.opacity).toBeCloseTo(0.45 ** 2.2)
    expect(0.45 ** 2.2).toBeCloseTo(0.1726, 3)
  })

  it('draws heatmap cells centred on the server positions (offset 0, 0)', () => {
    renderMap(true)
    expect(layer('heatmap').props).toMatchObject({ offset: [0, 0] })
  })

  it('moves the trucks with the hour and keeps route layers identical', () => {
    store.set(0)
    renderMap()
    const stretches = layer('route-stretches')
    const trucks = () => layer('truck-letters').props.data as unknown as { routeId: string }[]
    expect(trucks()).toHaveLength(3)
    act(() => store.set(48))
    expect(layer('route-stretches')).toBe(stretches)
    expect(trucks().length).toBeLessThan(3)
    act(() => store.set(0))
  })
})

describe('MapView hover and legend', () => {
  it('clears the hover popup when the pointer leaves the map, but keeps a pinned one', async () => {
    renderMap()
    const props = () =>
      layer('checkpoints').props as unknown as {
        onHover: (i: object) => void
        onClick: (i: object) => void
      }
    act(() => props().onHover({ object: datum(), x: 10, y: 20 }))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'mouse out' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    act(() => props().onClick({ object: datum(), x: 10, y: 20 }))
    await userEvent.click(screen.getByRole('button', { name: 'mouse out' }))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })

  it('shows only the compact shading key on the map, not the route-colour key', () => {
    renderMap(true)
    expect(screen.getByLabelText('Shading key')).toHaveTextContent('no shading = no forecast')
    expect(screen.queryByText(/Route colours/)).not.toBeInTheDocument()
  })

  it('does not interleave with the basemap, and keeps route layer data stable per hour', () => {
    store.set(0)
    renderMap(true)
    const data = layer('checkpoints').props.data
    const stretchData = layer('route-stretches').props.data
    act(() => store.set(9))
    expect(layer('checkpoints').props.data).toBe(data)
    expect(layer('route-stretches').props.data).toBe(stretchData)
    expect(overlayOptions.last).toMatchObject({ interleaved: false })
    act(() => store.set(0))
  })
})

describe('MapView', () => {
  it('shows a fallback message when the map cannot start, and ignores tile errors', async () => {
    renderMap()
    await userEvent.click(screen.getByRole('button', { name: 'tile error' }))
    expect(screen.getByTestId('map')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'webgl error' }))
    expect(screen.getByRole('alert')).toHaveTextContent(
      "The map can't be shown in this browser (WebGL is unavailable). Route details are still listed on the left.",
    )
  })

  it('closes a pinned popup on an empty map click but not on a layer click', async () => {
    renderMap()
    const props = () => layer('checkpoints').props as unknown as { onClick: (i: object) => void }
    act(() => props().onClick({ object: datum(), x: 10, y: 20 }))
    await userEvent.click(screen.getByRole('button', { name: 'map click' })) // same click as the layer's
    await new Promise((r) => setTimeout(r, 10))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'map click' })) // empty map
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('builds the layers bottom to top and shows the legend', () => {
    renderMap()
    expect(captured.layers.map((l) => l.id)).toEqual([
      'route-outlines',
      'route-stretches',
      'route-labels',
      'checkpoints',
      'trucks',
      'truck-letters',
      'truck-arrived',
    ])
    expect(screen.queryByLabelText('Shading key')).not.toBeInTheDocument() // no heatmap yet
  })

  it('opens the popup on hover, pins on click and closes on Esc', async () => {
    renderMap()
    const props = () =>
      layer('checkpoints').props as unknown as {
        onHover: (i: object) => void
        onClick: (i: object) => void
      }
    act(() => props().onHover({ object: datum(), x: 10, y: 20 }))
    expect(screen.getByRole('dialog')).toBeInTheDocument()

    act(() => props().onHover({ object: undefined }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    act(() => props().onClick({ object: datum(), x: 10, y: 20 }))
    act(() => props().onHover({ object: undefined }))
    expect(screen.getByRole('dialog')).toBeInTheDocument() // pinned

    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})
