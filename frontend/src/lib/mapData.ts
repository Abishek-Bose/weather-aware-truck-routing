import type { Checkpoint, Level, Route, RouteId } from '../api/types'
import { levelMeta, type MarkerShape } from './levels'

export type Rgba = [number, number, number, number]

export interface RouteState {
  recommendedId: RouteId | null
  hoveredId: RouteId | null
  selectedId: RouteId | null
}

export interface StretchDatum {
  routeId: RouteId
  level: Level
  path: [number, number][]
  color: Rgba
  width: number
  dashed: boolean
}

export interface OutlineDatum {
  routeId: RouteId
  path: [number, number][]
  color: Rgba
  width: number
}

export interface LabelDatum {
  routeId: RouteId
  position: [number, number]
}

export interface CheckpointDatum {
  routeId: RouteId
  checkpoint: Checkpoint
}

export const BASE_WIDTH = 5
export const RECOMMENDED_EXTRA = 2
export const OUTLINE_EXTRA = 3
export const DIM_ALPHA = Math.round(255 * 0.6)

export function hexToRgb(hex: string): [number, number, number] {
  const n = parseInt(hex.slice(1), 16)
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255]
}

/** Recommended route last, so it draws on top. Order is otherwise kept. */
export function drawOrder(routes: Route[], recommendedId: RouteId | null): Route[] {
  return [...routes].sort((a, b) => Number(a.id === recommendedId) - Number(b.id === recommendedId))
}

const alphaFor = (id: RouteId, s: RouteState) =>
  id === s.recommendedId || id === s.hoveredId || id === s.selectedId ? 255 : DIM_ALPHA
const widthFor = (id: RouteId, s: RouteState) =>
  BASE_WIDTH + (id === s.recommendedId ? RECOMMENDED_EXTRA : 0)

export function stretchData(routes: Route[], state: RouteState): StretchDatum[] {
  return drawOrder(routes, state.recommendedId).flatMap((route) =>
    route.stretches.map((st) => ({
      routeId: route.id,
      level: st.level,
      path: st.path,
      color: [...hexToRgb(levelMeta(st.level).color), alphaFor(route.id, state)] as Rgba,
      width: widthFor(route.id, state),
      dashed: st.level === 'Unknown',
    })),
  )
}

export function outlineData(routes: Route[], state: RouteState): OutlineDatum[] {
  return drawOrder(routes, state.recommendedId).map((route) => ({
    routeId: route.id,
    path: route.geometry,
    color: [15, 23, 42, alphaFor(route.id, state)],
    width: widthFor(route.id, state) + OUTLINE_EXTRA,
  }))
}

function haversineMi(a: [number, number], b: [number, number]): number {
  const rad = (d: number) => (d * Math.PI) / 180
  const h =
    Math.sin(rad(b[1] - a[1]) / 2) ** 2 +
    Math.cos(rad(a[1])) * Math.cos(rad(b[1])) * Math.sin(rad(b[0] - a[0]) / 2) ** 2
  return 2 * 3958.8 * Math.asin(Math.sqrt(h))
}

/** A point `fraction` of the way along a path, for placing the route letter. */
export function pointAlong(path: [number, number][], fraction: number): [number, number] {
  const lengths = path.slice(1).map((p, i) => haversineMi(path[i], p))
  const target = lengths.reduce((a, b) => a + b, 0) * fraction
  let walked = 0
  for (let i = 0; i < lengths.length; i++) {
    if (walked + lengths[i] >= target && lengths[i] > 0) {
      const t = (target - walked) / lengths[i]
      return [
        path[i][0] + (path[i + 1][0] - path[i][0]) * t,
        path[i][1] + (path[i + 1][1] - path[i][1]) * t,
      ]
    }
    walked += lengths[i]
  }
  return path[path.length - 1]
}

export function labelData(routes: Route[]): LabelDatum[] {
  return routes
    .filter((r) => r.geometry.length > 0)
    .map((r) => ({ routeId: r.id, position: pointAlong(r.geometry, 0.4) }))
}

export function checkpointData(routes: Route[], recommendedId: RouteId | null): CheckpointDatum[] {
  return drawOrder(routes, recommendedId).flatMap((route) =>
    route.checkpoints.map((checkpoint) => ({ routeId: route.id, checkpoint })),
  )
}

export function boundsOf(paths: [number, number][][]): [[number, number], [number, number]] | null {
  const pts = paths.flat()
  if (pts.length === 0) return null
  const lons = pts.map((p) => p[0])
  const lats = pts.map((p) => p[1])
  return [
    [Math.min(...lons), Math.min(...lats)],
    [Math.max(...lons), Math.max(...lats)],
  ]
}

export const LOW_ZOOM = 6

/** Low checkpoints are smaller below zoom 6; every other level keeps full size. */
export const checkpointSize = (level: Level, lowZoom: boolean): number =>
  level === 'Low' && lowZoom ? 9 : 16

const shapeSvg = (shape: MarkerShape, c: string): string => {
  switch (shape) {
    case 'dot':
      return `<circle cx="7" cy="7" r="5" fill="${c}" stroke="#fff" stroke-width="1.5"/>`
    case 'ring':
      return `<circle cx="7" cy="7" r="5" fill="#fff" stroke="${c}" stroke-width="2.5"/>`
    case 'double-ring':
      return `<circle cx="7" cy="7" r="6" fill="#fff" stroke="${c}" stroke-width="1.5"/><circle cx="7" cy="7" r="3" fill="none" stroke="${c}" stroke-width="1.5"/>`
    case 'cross':
      return `<circle cx="7" cy="7" r="6" fill="${c}"/><path d="M4.5 4.5l5 5m0-5l-5 5" stroke="#fff" stroke-width="1.6" stroke-linecap="round"/>`
    case 'dashed':
      return `<circle cx="7" cy="7" r="5.5" fill="#fff" stroke="${c}" stroke-width="1.8" stroke-dasharray="2.5 2"/>`
  }
}

const icons = new Map<Level, ReturnType<typeof buildIcon>>()

/** One SVG icon per level, same shapes as LevelMarker. Cached so deck.gl sees stable objects. */
export function iconFor(level: Level) {
  let icon = icons.get(level)
  if (!icon) {
    icon = buildIcon(level)
    icons.set(level, icon)
  }
  return icon
}

function buildIcon(level: Level) {
  const { color, shape } = levelMeta(level)
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 14 14">${shapeSvg(shape, color)}</svg>`
  return {
    id: level,
    url: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`,
    width: 64,
    height: 64,
    mask: false,
  }
}

export interface TruckDatum {
  routeId: RouteId
  position: [number, number]
  offsetPx: [number, number] // keeps trucks at the same point from overprinting
}

export interface ArrivedDatum {
  position: [number, number]
  text: string // one label per point, for example "Arrived: A, B"
}

export const TRUCK_SPREAD_PX = 22

const pointKey = (p: [number, number]) => `${p[0].toFixed(5)},${p[1].toFixed(5)}`

/** Trucks still on the road at an hour, and one "Arrived" label per destination point. */
export function truckData(
  routes: Route[],
  hour: number,
): { moving: TruckDatum[]; arrived: ArrivedDatum[] } {
  const groups = new Map<string, { position: [number, number]; ids: RouteId[] }>()
  const done = new Map<string, { position: [number, number]; ids: RouteId[] }>()
  for (const route of routes) {
    const position = route.truck_track[hour] ?? null
    const target = position ?? route.geometry[route.geometry.length - 1]
    if (!target) continue
    const bucket = position ? groups : done
    const key = pointKey(target)
    const entry = bucket.get(key) ?? { position: target, ids: [] }
    entry.ids.push(route.id)
    bucket.set(key, entry)
  }
  const moving = [...groups.values()].flatMap(({ position, ids }) =>
    ids.map((routeId, i): TruckDatum => ({
      routeId,
      position,
      offsetPx: [(i - (ids.length - 1) / 2) * TRUCK_SPREAD_PX, 0],
    })),
  )
  const arrived = [...done.values()].map(({ position, ids }) => ({
    position,
    text: `Arrived: ${ids.join(', ')}`,
  }))
  return { moving, arrived }
}

const TRUCK_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 24 24">' +
  '<rect x="1" y="6" width="13" height="9" rx="1" fill="#0F172A" stroke="#fff" stroke-width="1.5"/>' +
  '<path d="M14 9h4l3 3v3h-7z" fill="#0F172A" stroke="#fff" stroke-width="1.5" stroke-linejoin="round"/>' +
  '<circle cx="6" cy="17" r="2.2" fill="#0F172A" stroke="#fff" stroke-width="1.5"/>' +
  '<circle cx="17" cy="17" r="2.2" fill="#0F172A" stroke="#fff" stroke-width="1.5"/></svg>'

export const TRUCK_ICON = {
  id: 'truck',
  url: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(TRUCK_SVG)}`,
  width: 64,
  height: 64,
  mask: false,
}
