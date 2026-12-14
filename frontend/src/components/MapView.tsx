import { PathStyleExtension, type PathStyleExtensionProps } from '@deck.gl/extensions'
import { IconLayer, PathLayer, TextLayer } from '@deck.gl/layers'
import Box from '@mui/material/Box'
import Typography from '@mui/material/Typography'
import 'maplibre-gl/dist/maplibre-gl.css'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Map as MapGL, type MapRef } from 'react-map-gl/maplibre'
import type { HeatmapResponse, Metric, Route, RouteId } from '../api/types'
import type { HourStore } from '../lib/hourStore'
import {
  LOW_ZOOM,
  boundsOf,
  checkpointData,
  checkpointSize,
  iconFor,
  labelData,
  outlineData,
  stretchData,
  type CheckpointDatum,
  type LabelDatum,
  type OutlineDatum,
  type StretchDatum,
} from '../lib/mapData'
import CheckpointPopup from './CheckpointPopup'
import HourLayers from './HourLayers'
import MapLegend from './MapLegend'

export interface MapProps {
  routes: Route[]
  recommendedId: RouteId | null
  selectedId: RouteId | null
  hoveredId: RouteId | null
  onHover: (id: RouteId | null) => void
  onSelect: (id: RouteId) => void
  heatmap: HeatmapResponse | undefined
  metric: Metric
  hourStore: HourStore
  fitTick: number // bumped on every card or route click, so re-selecting fits again
}

const STYLE_URL = 'https://tiles.openfreemap.org/styles/positron'
const INITIAL_VIEW = { longitude: -98.5, latitude: 39.5, zoom: 3.5 }

interface PopupState {
  datum: CheckpointDatum
  x: number
  y: number
  pinned: boolean
  routes: Route[] // the plan this popup belongs to; it is hidden once a new plan arrives
}

export default function MapView({
  routes,
  recommendedId,
  selectedId,
  hoveredId,
  onHover,
  onSelect,
  heatmap,
  metric,
  hourStore,
  fitTick,
}: MapProps) {
  const mapRef = useRef<MapRef>(null)
  const [layerClicks] = useState(() => new Set<'layer'>())
  const [mapFailed, setMapFailed] = useState(false)
  const [popup, setPopup] = useState<PopupState | null>(null)
  const [lowZoom, setLowZoom] = useState(INITIAL_VIEW.zoom < LOW_ZOOM)

  const routeLayers = useMemo(() => {
    const state = { recommendedId, hoveredId, selectedId }
    const routeProps = {
      pickable: true,
      onHover: (info: { object?: StretchDatum }) => onHover(info.object?.routeId ?? null),
      onClick: (info: { object?: StretchDatum }) => {
        if (!info.object) return
        layerClicks.add('layer')
        onSelect(info.object.routeId)
      },
    }
    return [
      new PathLayer<OutlineDatum>({
        id: 'route-outlines',
        data: outlineData(routes, state),
        getPath: (d) => d.path,
        getColor: (d) => d.color,
        getWidth: (d) => d.width,
        widthUnits: 'pixels',
        capRounded: true,
        jointRounded: true,
      }),
      new PathLayer<StretchDatum, PathStyleExtensionProps<StretchDatum>>({
        id: 'route-stretches',
        data: stretchData(routes, state),
        getPath: (d) => d.path,
        getColor: (d) => d.color,
        getWidth: (d) => d.width,
        getDashArray: (d) => (d.dashed ? [4, 3] : [1, 0]),
        dashJustified: true,
        widthUnits: 'pixels',
        capRounded: true,
        jointRounded: true,
        extensions: [new PathStyleExtension({ dash: true })],
        ...routeProps,
      }),
      new TextLayer<LabelDatum>({
        id: 'route-labels',
        data: labelData(routes),
        getPosition: (d) => d.position,
        getText: (d) => d.routeId,
        getSize: 14,
        fontWeight: 700,
        background: true,
        backgroundPadding: [5, 2],
        getBackgroundColor: [255, 255, 255, 255],
        getColor: [15, 23, 42, 255],
      }),
      new IconLayer<CheckpointDatum>({
        id: 'checkpoints',
        data: checkpointData(routes, recommendedId),
        getPosition: (d) => [d.checkpoint.lon, d.checkpoint.lat],
        getIcon: (d) => iconFor(d.checkpoint.levels.overall),
        getSize: (d) => checkpointSize(d.checkpoint.levels.overall, lowZoom),
        updateTriggers: { getSize: [lowZoom] },
        pickable: true,
        onHover: (info) =>
          setPopup((prev) =>
            prev?.pinned
              ? prev
              : info.object
                ? { datum: info.object, x: info.x, y: info.y, pinned: false, routes }
                : null,
          ),
        onClick: (info) => {
          if (!info.object) return
          layerClicks.add('layer')
          setPopup({ datum: info.object, x: info.x, y: info.y, pinned: true, routes })
        },
      }),
    ]
  }, [routes, recommendedId, selectedId, hoveredId, lowZoom, onHover, onSelect, layerClicks])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setPopup(null)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const fit = (paths: [number, number][][]) => {
    const bounds = boundsOf(paths)
    if (bounds) mapRef.current?.fitBounds(bounds, { padding: 60, duration: 600 })
  }

  // A new plan fits every route; selecting a route fits that route.
  useEffect(() => {
    fit(routes.map((r) => r.geometry))
  }, [routes])
  useEffect(() => {
    const route = routes.find((r) => r.id === selectedId)
    if (route) fit([route.geometry])
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId, fitTick])

  // A click on empty map closes a pinned popup. Layer clicks set the flag first, so they keep it.
  const onMapClick = () => {
    setTimeout(() => {
      if (!layerClicks.has('layer')) setPopup(null)
      layerClicks.clear()
    }, 0)
  }

  // Leaving the map clears the hover state; a pinned popup stays until Esc or an empty click.
  const onMapLeave = () => {
    setPopup((prev) => (prev?.pinned ? prev : null))
    onHover(null)
  }

  // Tile and source errors are transient. Anything else (no WebGL, style failure) is fatal here.
  const onMapError = (e: { error: Error & { sourceId?: string } }) => {
    if (!e.error?.sourceId) setMapFailed(true)
  }

  if (mapFailed) {
    return (
      <Box
        component="section"
        aria-label="Map"
        role="alert"
        sx={{ height: '100%', display: 'grid', placeItems: 'center', p: 3, background: '#E2E8F0' }}
      >
        <Typography>
          The map can&apos;t be shown in this browser (WebGL is unavailable). Route details are
          still listed on the left.
        </Typography>
      </Box>
    )
  }

  return (
    <Box component="section" aria-label="Map" sx={{ position: 'relative', height: '100%' }}>
      <MapGL
        ref={mapRef}
        initialViewState={INITIAL_VIEW}
        mapStyle={STYLE_URL}
        style={{ width: '100%', height: '100%' }}
        onLoad={() => fit(routes.map((r) => r.geometry))}
        onClick={onMapClick}
        onMouseOut={onMapLeave}
        onError={onMapError}
        onZoomEnd={(e) => setLowZoom(e.viewState.zoom < LOW_ZOOM)}
      >
        <HourLayers
          routes={routes}
          routeLayers={routeLayers}
          heatmap={heatmap}
          metric={metric}
          store={hourStore}
        />
      </MapGL>
      <MapLegend metric={heatmap ? metric : null} />
      {popup && popup.routes === routes && (
        <CheckpointPopup checkpoint={popup.datum.checkpoint} x={popup.x} y={popup.y} />
      )}
    </Box>
  )
}
