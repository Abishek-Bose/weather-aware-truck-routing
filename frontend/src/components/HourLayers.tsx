import type { Layer } from '@deck.gl/core'
import { GridCellLayer, IconLayer, TextLayer } from '@deck.gl/layers'
import { MapboxOverlay } from '@deck.gl/mapbox'
import { useEffect, useMemo, useState } from 'react'
import { useControl } from 'react-map-gl/maplibre'
import type { HeatmapResponse, Metric, Route } from '../api/types'
import {
  HEATMAP_OPACITY,
  MILE_M,
  buildColorBuffers,
  cellPositions,
  layerOpacity,
} from '../lib/heatmap'
import { useHour, type HourStore } from '../lib/hourStore'
import { TRUCK_ICON, truckData, type ArrivedDatum, type TruckDatum } from '../lib/mapData'

const FADE_DELAY_MS = 500 // the heatmap fades in after the routes
const FADE_STEPS = 8
const FADE_STEP_MS = 50

interface Props {
  routes: Route[]
  routeLayers: Layer[]
  heatmap: HeatmapResponse | undefined
  metric: Metric
  store: HourStore
}

/** Fades the heatmap in once per response. State changes only during the fade itself. */
function useFadeIn(key: unknown): number {
  const [fade, setFade] = useState<{ key: unknown; step: number }>({ key: null, step: 0 })
  useEffect(() => {
    if (!key) return
    let timer: ReturnType<typeof setInterval> | undefined
    const start = setTimeout(() => {
      let step = 0
      timer = setInterval(() => {
        step += 1
        setFade({ key, step })
        if (step >= FADE_STEPS) clearInterval(timer)
      }, FADE_STEP_MS)
    }, FADE_DELAY_MS)
    return () => {
      clearTimeout(start)
      clearInterval(timer)
    }
  }, [key])
  return fade.key === key ? (fade.step / FADE_STEPS) * HEATMAP_OPACITY : 0
}

/**
 * The only map component that reads the slider hour. Route layers arrive prebuilt, so scrubbing
 * swaps one colour buffer and moves the trucks, and nothing else is recomputed or re-rendered.
 */
export default function HourLayers({ routes, routeLayers, heatmap, metric, store }: Props) {
  const hour = useHour(store)
  const opacity = useFadeIn(heatmap)

  const positions = useMemo(() => (heatmap ? cellPositions(heatmap) : null), [heatmap])
  const buffers = useMemo(
    () => (heatmap ? buildColorBuffers(heatmap, metric) : null),
    [heatmap, metric],
  )

  const heatmapLayer = useMemo(() => {
    if (!heatmap || !positions || !buffers) return null
    const colors = buffers[Math.min(hour, buffers.length - 1)]
    return new GridCellLayer({
      id: 'heatmap',
      data: {
        length: heatmap.cells.lat.length,
        attributes: {
          getPosition: { value: positions, size: 2 },
          getFillColor: { value: colors, size: 4 },
        },
      } as unknown as unknown[],
      cellSize: heatmap.spacing_mi * MILE_M,
      offset: [0, 0], // the server sends cell centres, not bottom-left corners
      coverage: 1,
      extruded: false,
      pickable: false,
      opacity: layerOpacity(opacity),
    })
  }, [heatmap, positions, buffers, hour, opacity])

  const truckLayers = useMemo(() => {
    const { moving, arrived } = truckData(routes, hour)
    return [
      new IconLayer<TruckDatum>({
        id: 'trucks',
        data: moving,
        getPosition: (d) => d.position,
        getIcon: () => TRUCK_ICON,
        getSize: 30,
        getPixelOffset: (d) => d.offsetPx,
      }),
      new TextLayer<TruckDatum>({
        id: 'truck-letters',
        data: moving,
        getPosition: (d) => d.position,
        getText: (d) => d.routeId,
        getPixelOffset: (d) => [d.offsetPx[0], -24],
        getSize: 13,
        fontWeight: 700,
        background: true,
        backgroundPadding: [4, 1],
        getBackgroundColor: [255, 255, 255, 255],
        getColor: [15, 23, 42, 255],
      }),
      new TextLayer<ArrivedDatum>({
        id: 'truck-arrived',
        data: arrived,
        getPosition: (d) => d.position,
        getText: (d) => d.text,
        getPixelOffset: [0, 22],
        getSize: 12,
        fontWeight: 700,
        background: true,
        backgroundPadding: [4, 1],
        getBackgroundColor: [255, 255, 255, 255],
        getColor: [15, 23, 42, 255],
      }),
    ]
  }, [routes, hour])

  // Heatmap below the routes; trucks above the checkpoints.
  const layers = useMemo(
    () => [...(heatmapLayer ? [heatmapLayer] : []), ...routeLayers, ...truckLayers],
    [heatmapLayer, routeLayers, truckLayers],
  )

  // Not interleaved: deck draws on its own canvas, so a layer prop change on an hour step does
  // not make MapLibre redraw the whole vector basemap.
  const overlay = useControl<MapboxOverlay>(() => new MapboxOverlay({ interleaved: false, layers }))
  useEffect(() => {
    overlay.setProps({ layers })
  }, [overlay, layers])
  return null
}
